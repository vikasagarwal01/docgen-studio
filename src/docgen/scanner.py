"""Repository scanner: gitignore-aware traversal, tree building, and module grouping."""

from __future__ import annotations

import fnmatch
import hashlib
import os
from pathlib import Path

from docgen.models import FileInfo, ModuleGroup, RepoScan
from docgen.parser import detect_language, parse_file_symbols

DEFAULT_IGNORE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "dist",
        "build",
        "target",
        ".next",
        ".nuxt",
        ".idea",
        ".vscode",
        "coverage",
        "htmlcov",
    }
)

DEFAULT_IGNORE_FILES: frozenset[str] = frozenset(
    {
        ".DS_Store",
        "Thumbs.db",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "Cargo.lock",
        ".docgen-cache.json",
    }
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".svg",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".7z",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".pyc",
        ".pyo",
        ".whl",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".mp3",
        ".mp4",
        ".wav",
        ".sqlite",
        ".db",
    }
)

METADATA_FILENAMES: frozenset[str] = frozenset(
    {
        "README.md",
        "README.rst",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "package.json",
        "Cargo.toml",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "Dockerfile",
        "docker-compose.yml",
        "Makefile",
    }
)


def _load_gitignore_patterns(root: Path) -> list[str]:
    gitignore = root / ".gitignore"
    if not gitignore.is_file():
        return []
    patterns: list[str] = []
    for raw_line in gitignore.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        patterns.append(line.rstrip("/"))
    return patterns


def _is_ignored(
    rel_path: str,
    name: str,
    is_dir: bool,
    gitignore_patterns: list[str],
    extra_ignores: list[str],
) -> bool:
    if is_dir and name in DEFAULT_IGNORE_DIRS:
        return True
    if not is_dir and name in DEFAULT_IGNORE_FILES:
        return True
    if not is_dir and Path(name).suffix.lower() in BINARY_EXTENSIONS:
        return True

    posix_rel = rel_path.replace("\\", "/")
    for pattern in [*gitignore_patterns, *extra_ignores]:
        pat = pattern.strip().lstrip("/")
        if not pat:
            continue
        if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(posix_rel, pat):
            return True
        if "/" not in pat and any(fnmatch.fnmatch(part, pat) for part in posix_rel.split("/")):
            return True
    return False


def _build_ascii_tree(root_name: str, rel_paths: list[str]) -> str:
    """Build a clean ASCII directory tree from sorted relative paths."""
    tree: dict = {}
    for rel in sorted(rel_paths):
        parts = rel.replace("\\", "/").split("/")
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = None

    lines = [f"{root_name}/"]

    def _walk(node: dict, prefix: str = "") -> None:
        items = sorted(node.items(), key=lambda kv: (kv[1] is None, kv[0].lower()))
        for idx, (name, child) in enumerate(items):
            is_last = idx == len(items) - 1
            connector = "└── " if is_last else "├── "
            suffix = "/" if isinstance(child, dict) else ""
            lines.append(f"{prefix}{connector}{name}{suffix}")
            if isinstance(child, dict):
                extension = "    " if is_last else "│   "
                _walk(child, prefix + extension)

    _walk(tree)
    return "\n".join(lines)


def _group_into_modules(files: list[FileInfo]) -> list[ModuleGroup]:
    """Group files into logical modules by directory (up to depth 2)."""
    groups: dict[str, list[FileInfo]] = {}
    for f in files:
        parts = f.rel_path.replace("\\", "/").split("/")
        if len(parts) == 1:
            mod_dir = "."
        elif parts[0] in ("src", "lib", "app", "packages", "pkg") and len(parts) >= 3:
            mod_dir = f"{parts[0]}/{parts[1]}"
        else:
            mod_dir = parts[0]
        groups.setdefault(mod_dir, []).append(f)

    result: list[ModuleGroup] = []
    for mod_dir in sorted(groups.keys()):
        name = "root" if mod_dir == "." else mod_dir
        result.append(ModuleGroup(name=name, directory=mod_dir, files=groups[mod_dir]))
    return result


def scan_repository(
    repo_path: str | Path,
    *,
    max_files: int = 200,
    max_file_bytes: int = 200_000,
    extra_ignores: list[str] | None = None,
    include_content: bool = True,
) -> RepoScan:
    """Scan a repository and extract structure, metadata, and code symbols."""
    root = Path(repo_path).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: {root}")

    gitignore_patterns = _load_gitignore_patterns(root)
    extra = extra_ignores or []

    files: list[FileInfo] = []
    metadata_files: dict[str, str] = {}
    language_stats: dict[str, int] = {}
    skipped_files = 0
    all_rel_paths: list[str] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dir_rel = Path(dirpath).relative_to(root)
        # Prune ignored directories in-place
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            rel = (dir_rel / d).as_posix() if str(dir_rel) != "." else d
            if not _is_ignored(rel, d, True, gitignore_patterns, extra):
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            rel = (dir_rel / fname).as_posix() if str(dir_rel) != "." else fname
            if _is_ignored(rel, fname, False, gitignore_patterns, extra):
                continue

            full_path = Path(dirpath) / fname
            try:
                size = full_path.stat().st_size
            except OSError:
                skipped_files += 1
                continue

            all_rel_paths.append(rel)

            if len(files) >= max_files or size > max_file_bytes:
                skipped_files += 1
                continue

            try:
                raw_bytes = full_path.read_bytes()
                if b"\x00" in raw_bytes[:4096]:  # Binary check
                    skipped_files += 1
                    continue
                text = raw_bytes.decode("utf-8", errors="replace")
            except OSError:
                skipped_files += 1
                continue

            content_hash = hashlib.sha256(raw_bytes).hexdigest()[:16]
            language = detect_language(full_path)
            language_stats[language] = language_stats.get(language, 0) + 1

            symbols, imports, module_doc = parse_file_symbols(text, language)
            line_count = text.count("\n") + (1 if text and not text.endswith("\n") else 0)

            if fname in METADATA_FILENAMES or rel in METADATA_FILENAMES:
                metadata_files[rel] = text[:6000]

            files.append(
                FileInfo(
                    rel_path=rel,
                    language=language,
                    size_bytes=size,
                    line_count=line_count,
                    content_hash=content_hash,
                    content=text if include_content else "",
                    symbols=symbols,
                    imports=imports,
                    module_docstring=module_doc,
                )
            )

    tree_text = _build_ascii_tree(root.name, all_rel_paths)
    modules = _group_into_modules(files)

    return RepoScan(
        root_path=str(root),
        repo_name=root.name,
        tree_text=tree_text,
        files=files,
        modules=modules,
        metadata_files=metadata_files,
        language_stats=dict(sorted(language_stats.items(), key=lambda kv: -kv[1])),
        skipped_files=skipped_files,
    )
