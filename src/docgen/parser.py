"""AST and regex-based symbol extraction for source files."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from docgen.models import SymbolInfo

EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".cs": "C#",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cpp": "C++",
    ".cc": "C++",
    ".c": "C",
    ".h": "C/C++",
    ".hpp": "C++",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".md": "Markdown",
    ".toml": "TOML",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".json": "JSON",
    ".html": "HTML",
    ".css": "CSS",
}

# Lightweight patterns for non-Python languages
_REGEX_PATTERNS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "TypeScript": [
        ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_]\w*(?:<[^>]+>)?)", re.M)),
        ("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_]\w*(?:<[^>]+>)?)\s*=", re.M)),
        ("class", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_]\w*)", re.M)),
        ("function", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_]\w*\s*\([^)]*\))", re.M)),
        ("function", re.compile(r"^\s*export\s+(?:const|let)\s+([A-Za-z_]\w*)\s*=\s*(?:async\s+)?\([^)]*\)\s*=>", re.M)),
    ],
    "JavaScript": [
        ("class", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?class\s+([A-Za-z_]\w*)", re.M)),
        ("function", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_]\w*\s*\([^)]*\))", re.M)),
        ("function", re.compile(r"^\s*(?:export\s+)?(?:const|let)\s+([A-Za-z_]\w*)\s*=\s*(?:async\s+)?\([^)]*\)\s*=>", re.M)),
    ],
    "Go": [
        ("struct", re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+struct\b", re.M)),
        ("interface", re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+interface\b", re.M)),
        ("function", re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_]\w*\s*\([^)]*\))", re.M)),
    ],
    "Rust": [
        ("struct", re.compile(r"^\s*(?:pub(?:\([^)]+\))?\s+)?struct\s+([A-Za-z_]\w*)", re.M)),
        ("enum", re.compile(r"^\s*(?:pub(?:\([^)]+\))?\s+)?enum\s+([A-Za-z_]\w*)", re.M)),
        ("trait", re.compile(r"^\s*(?:pub(?:\([^)]+\))?\s+)?trait\s+([A-Za-z_]\w*)", re.M)),
        ("function", re.compile(r"^\s*(?:pub(?:\([^)]+\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*\s*\([^)]*\))", re.M)),
    ],
    "Java": [
        ("class", re.compile(r"^\s*(?:public|private|protected)?\s*(?:abstract|final)?\s*(?:class|interface|enum|record)\s+([A-Za-z_]\w*)", re.M)),
    ],
    "C#": [
        ("class", re.compile(r"^\s*(?:public|private|internal|protected)?\s*(?:static|abstract|sealed|partial)?\s*(?:class|interface|struct|record|enum)\s+([A-Za-z_]\w*)", re.M)),
    ],
}


def detect_language(path: Path) -> str:
    """Detect programming or markup language from file extension or name."""
    suffix = path.suffix.lower()
    if suffix in EXTENSION_TO_LANGUAGE:
        return EXTENSION_TO_LANGUAGE[suffix]
    name = path.name.lower()
    if name in ("dockerfile", "makefile", "jenkinsfile"):
        return name.capitalize()
    return "Other"


def parse_file_symbols(
    content: str, language: str
) -> tuple[list[SymbolInfo], list[str], str]:
    """Extract symbols, imports, and module docstring from source code.

    Returns:
        Tuple of (symbols, imports, module_docstring).
    """
    if language == "Python":
        return _parse_python(content)
    if language in _REGEX_PATTERNS:
        return _parse_with_regex(content, language), [], ""
    return [], [], ""


def _parse_python(content: str) -> tuple[list[SymbolInfo], list[str], str]:
    """Parse Python source using the built-in ast module."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return [], [], ""

    module_doc = ast.get_docstring(tree) or ""
    imports: list[str] = []
    symbols: list[SymbolInfo] = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names = ", ".join(a.name for a in node.names[:5])
            imports.append(f"{mod} ({names})" if mod else names)
        elif isinstance(node, ast.ClassDef):
            symbols.append(_extract_python_class(node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(_extract_python_function(node))

    return symbols, imports, module_doc


def _extract_python_class(node: ast.ClassDef) -> SymbolInfo:
    bases = [ast.unparse(b) for b in node.bases]
    base_str = f"({', '.join(bases)})" if bases else ""
    decorators = [ast.unparse(d) for d in node.decorator_list]
    methods: list[SymbolInfo] = []
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            methods.append(_extract_python_function(item))
    return SymbolInfo(
        kind="class",
        name=node.name,
        signature=f"class {node.name}{base_str}",
        line_start=node.lineno,
        docstring=ast.get_docstring(node) or "",
        decorators=decorators,
        children=methods,
    )


def _extract_python_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> SymbolInfo:
    is_async = isinstance(node, ast.AsyncFunctionDef)
    prefix = "async def" if is_async else "def"
    args_str = ast.unparse(node.args)
    ret_str = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    decorators = [ast.unparse(d) for d in node.decorator_list]
    return SymbolInfo(
        kind="async_function" if is_async else "function",
        name=node.name,
        signature=f"{prefix} {node.name}({args_str}){ret_str}",
        line_start=node.lineno,
        docstring=ast.get_docstring(node) or "",
        decorators=decorators,
    )


def _parse_with_regex(content: str, language: str) -> list[SymbolInfo]:
    """Fallback regex-based symbol extractor for non-Python languages."""
    symbols: list[SymbolInfo] = []
    seen: set[tuple[str, str]] = set()
    for kind, pattern in _REGEX_PATTERNS.get(language, []):
        for match in pattern.finditer(content):
            raw_sig = " ".join(match.group(1).split())
            name = raw_sig.split("(")[0].split("<")[0].strip()
            key = (kind, name)
            if key in seen:
                continue
            seen.add(key)
            line_num = content[: match.start()].count("\n") + 1
            symbols.append(
                SymbolInfo(
                    kind=kind,
                    name=name,
                    signature=raw_sig,
                    line_start=line_num,
                )
            )
    symbols.sort(key=lambda s: s.line_start)
    return symbols
