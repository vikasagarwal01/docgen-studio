"""Documentation generation pipeline using parsed repository structure and LLMs."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from docgen.llm import LLMClient
from docgen.models import FileInfo, ModuleGroup, RepoScan, SymbolInfo

OVERVIEW_SYSTEM_PROMPT = """You are a senior software architect and technical writer.
Your task is to generate clear, accurate, human-readable repository overview documentation in Markdown.
Base every statement strictly on the provided repository tree, metadata files, and extracted code symbols.
Do not invent files, commands, or APIs that do not appear in the provided context.
Include:
1. Project title and concise summary of what it does.
2. Key features / capabilities.
3. Architecture overview with a valid Mermaid diagram (`flowchart TD` or `flowchart LR`) showing how the main modules interact.
4. Repository structure breakdown.
5. Tech stack, dependencies, and setup/usage instructions (only what is supported by the metadata/code)."""

MODULE_SYSTEM_PROMPT = """You are a senior software engineer writing module-level documentation.
Your task is to document the given module clearly and concisely in Markdown for developers onboarding to the codebase.
Base every detail strictly on the provided source files and extracted symbols.
Include:
1. Module purpose and responsibilities.
2. Key files and what each one does.
3. Core classes, functions, and data structures (with brief explanations of parameters/behavior).
4. Internal dependencies and how this module interacts with the rest of the project.
5. Short usage example if evident from the code."""


@dataclass(slots=True)
class GenerationResult:
    """Summary of generated documentation artifacts."""

    output_dir: str
    generated_files: list[str] = field(default_factory=list)
    cached_files: list[str] = field(default_factory=list)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip("/")).strip("-").lower()
    return slug or "root"


def _module_hash(module: ModuleGroup, model: str) -> str:
    h = hashlib.sha256()
    h.update(model.encode("utf-8"))
    for f in sorted(module.files, key=lambda x: x.rel_path):
        h.update(f.rel_path.encode("utf-8"))
        h.update(f.content_hash.encode("utf-8"))
    return h.hexdigest()[:16]


def _overview_hash(scan: RepoScan, model: str) -> str:
    h = hashlib.sha256()
    h.update(model.encode("utf-8"))
    h.update(scan.tree_text.encode("utf-8"))
    for k in sorted(scan.metadata_files.keys()):
        h.update(k.encode("utf-8"))
        h.update(scan.metadata_files[k].encode("utf-8", errors="replace"))
    return h.hexdigest()[:16]


def _format_symbols(symbols: list[SymbolInfo], indent: int = 0) -> list[str]:
    lines: list[str] = []
    pad = "  " * indent
    for sym in symbols:
        doc_first = sym.docstring.splitlines()[0].strip() if sym.docstring else ""
        doc_suffix = f" — {doc_first}" if doc_first else ""
        lines.append(f"{pad}- `{sym.signature}` (L{sym.line_start}){doc_suffix}")
        if sym.children:
            lines.extend(_format_symbols(sym.children, indent + 1))
    return lines


def build_overview_prompt(scan: RepoScan, max_chars: int = 45_000) -> str:
    """Build the prompt for generating the repository overview."""
    parts: list[str] = [
        f"# Repository: {scan.repo_name}",
        "",
        "## Language Breakdown",
    ]
    for lang, count in scan.language_stats.items():
        parts.append(f"- {lang}: {count} file(s)")

    parts.extend(["", "## Directory Tree", "```text", scan.tree_text, "```", ""])

    if scan.metadata_files:
        parts.append("## Key Metadata & Configuration Files")
        for path, content in sorted(scan.metadata_files.items()):
            parts.extend([f"### `{path}`", "```", content[:4000], "```", ""])

    parts.append("## Module & Symbol Index")
    for mod in scan.modules:
        parts.append(f"### Module `{mod.name}` ({len(mod.files)} files, {mod.total_lines} lines)")
        for f in mod.files:
            doc_hint = f" — {f.module_docstring.splitlines()[0]}" if f.module_docstring else ""
            parts.append(f"- **{f.rel_path}** ({f.language}, {f.line_count} lines){doc_hint}")
            if f.symbols:
                parts.extend(_format_symbols(f.symbols[:15], indent=1))
        parts.append("")

    prompt = "\n".join(parts)
    if len(prompt) > max_chars:
        prompt = prompt[:max_chars] + "\n\n[Context truncated to fit budget]"
    return prompt


def build_module_prompt(
    scan: RepoScan, module: ModuleGroup, max_chars: int = 45_000
) -> str:
    """Build the prompt for documenting a specific module."""
    parts: list[str] = [
        f"# Module: {module.name} (in repository `{scan.repo_name}`)",
        f"Directory: `{module.directory}` | Files: {len(module.files)} | Total lines: {module.total_lines}",
        "",
        "## Repository Context (Tree)",
        "```text",
        scan.tree_text[:4000],
        "```",
        "",
        "## Files in This Module",
    ]

    budget_remaining = max_chars - sum(len(p) + 1 for p in parts)
    per_file_budget = max(1500, budget_remaining // max(1, len(module.files)))

    for f in module.files:
        section: list[str] = [f"### `{f.rel_path}` ({f.language}, {f.line_count} lines)"]
        if f.module_docstring:
            section.append(f"Module docstring: {f.module_docstring}")
        if f.imports:
            section.append(f"Imports: {', '.join(f.imports[:20])}")
        if f.symbols:
            section.append("Extracted symbols:")
            section.extend(_format_symbols(f.symbols))
        if f.content:
            snippet = f.content[:per_file_budget]
            if len(f.content) > per_file_budget:
                snippet += "\n# ... [truncated]"
            section.extend(["```", snippet, "```"])
        section.append("")
        parts.extend(section)

    prompt = "\n".join(parts)
    if len(prompt) > max_chars:
        prompt = prompt[:max_chars] + "\n\n[Context truncated to fit budget]"
    return prompt


def build_api_reference(scan: RepoScan) -> str:
    """Build a deterministic Markdown API reference from extracted AST/regex symbols."""
    lines: list[str] = [
        f"# API & Symbol Reference — {scan.repo_name}",
        "",
        "Automatically extracted from source files.",
        "",
    ]

    any_symbols = False
    for mod in scan.modules:
        mod_files_with_symbols = [f for f in mod.files if f.symbols]
        if not mod_files_with_symbols:
            continue
        any_symbols = True
        lines.append(f"## Module `{mod.name}`")
        lines.append("")
        for f in mod_files_with_symbols:
            lines.append(f"### `{f.rel_path}`")
            if f.module_docstring:
                lines.append(f"> {f.module_docstring.splitlines()[0]}")
            lines.append("")
            for sym in f.symbols:
                lines.append(f"- **`{sym.signature}`** *(line {sym.line_start})*")
                if sym.docstring:
                    lines.append(f"  - {sym.docstring.splitlines()[0]}")
                for child in sym.children:
                    lines.append(f"  - `{child.signature}` *(line {child.line_start})*")
                    if child.docstring:
                        lines.append(f"    - {child.docstring.splitlines()[0]}")
            lines.append("")

    if not any_symbols:
        lines.append("_No code symbols were extracted from the scanned files._")

    return "\n".join(lines).rstrip() + "\n"


def _load_cache(cache_path: Path) -> dict[str, str]:
    if not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache_path: Path, cache: dict[str, str]) -> None:
    cache_path.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")


def generate_documentation(
    scan: RepoScan,
    client: LLMClient,
    output_dir: str | Path,
    *,
    force: bool = False,
    single_file: bool = False,
    max_context_chars: int = 45_000,
) -> GenerationResult:
    """Generate human-readable Markdown documentation for a scanned repository."""
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cache_path = out / ".docgen-cache.json"
    cache = {} if force else _load_cache(cache_path)
    new_cache = dict(cache)

    result = GenerationResult(output_dir=str(out))

    # 1. Overview
    overview_key = "overview"
    ov_hash = _overview_hash(scan, client.model)
    overview_path = out / ("DOCUMENTATION.md" if single_file else "overview.md")

    if not force and cache.get(overview_key) == ov_hash and overview_path.is_file():
        overview_text = overview_path.read_text(encoding="utf-8")
        result.cached_files.append(str(overview_path))
    else:
        overview_prompt = build_overview_prompt(scan, max_chars=max_context_chars)
        overview_text = client.generate(OVERVIEW_SYSTEM_PROMPT, overview_prompt)
        new_cache[overview_key] = ov_hash
        if not single_file:
            overview_path.write_text(overview_text + "\n", encoding="utf-8")
            result.generated_files.append(str(overview_path))

    # 2. Per-module documentation
    module_docs: list[tuple[ModuleGroup, Path, str]] = []
    if not single_file:
        (out / "modules").mkdir(parents=True, exist_ok=True)

    for mod in scan.modules:
        slug = _slugify(mod.name)
        mod_key = f"module:{slug}"
        m_hash = _module_hash(mod, client.model)
        mod_path = out / "modules" / f"{slug}.md"

        if not single_file and not force and cache.get(mod_key) == m_hash and mod_path.is_file():
            mod_text = mod_path.read_text(encoding="utf-8")
            result.cached_files.append(str(mod_path))
        else:
            mod_prompt = build_module_prompt(scan, mod, max_chars=max_context_chars)
            mod_text = client.generate(MODULE_SYSTEM_PROMPT, mod_prompt)
            new_cache[mod_key] = m_hash
            if not single_file:
                mod_path.write_text(mod_text + "\n", encoding="utf-8")
                result.generated_files.append(str(mod_path))

        module_docs.append((mod, mod_path, mod_text))

    # 3. Deterministic API Reference
    api_ref_text = build_api_reference(scan)

    if single_file:
        combined: list[str] = [overview_text, "", "---", ""]
        for mod, _, mod_text in module_docs:
            combined.extend([mod_text, "", "---", ""])
        combined.append(api_ref_text)
        overview_path.write_text("\n".join(combined).rstrip() + "\n", encoding="utf-8")
        result.generated_files.append(str(overview_path))
    else:
        api_ref_path = out / "api-reference.md"
        api_ref_path.write_text(api_ref_text, encoding="utf-8")
        result.generated_files.append(str(api_ref_path))

        # 4. SUMMARY.md index
        summary_lines = [
            f"# {scan.repo_name} — Documentation Index",
            "",
            f"- [Overview & Architecture](overview.md)",
            f"- [API & Symbol Reference](api-reference.md)",
            "",
            "## Modules",
            "",
        ]
        for mod, mod_path, _ in module_docs:
            rel_mod = mod_path.relative_to(out).as_posix()
            summary_lines.append(
                f"- [{mod.name}]({rel_mod}) ({len(mod.files)} files, {mod.total_lines} lines)"
            )
        summary_path = out / "SUMMARY.md"
        summary_path.write_text("\n".join(summary_lines).rstrip() + "\n", encoding="utf-8")
        result.generated_files.append(str(summary_path))

    _save_cache(cache_path, new_cache)
    return result
