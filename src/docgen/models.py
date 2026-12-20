"""Data models representing scanned repository structures and extracted symbols."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SymbolInfo:
    """Represents a parsed code symbol (class, function, method, interface, etc.)."""

    kind: str  # e.g., "class", "function", "async_function", "interface", "type"
    name: str
    signature: str
    line_start: int
    docstring: str = ""
    decorators: list[str] = field(default_factory=list)
    children: list[SymbolInfo] = field(default_factory=list)


@dataclass(slots=True)
class FileInfo:
    """Represents a source or config file within the repository."""

    rel_path: str
    language: str
    size_bytes: int
    line_count: int
    content_hash: str
    content: str = ""
    symbols: list[SymbolInfo] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    module_docstring: str = ""


@dataclass(slots=True)
class ModuleGroup:
    """Logical grouping of files (typically by top-level or package directory)."""

    name: str
    directory: str
    files: list[FileInfo] = field(default_factory=list)

    @property
    def total_lines(self) -> int:
        return sum(f.line_count for f in self.files)

    @property
    def languages(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for f in self.files:
            counts[f.language] = counts.get(f.language, 0) + 1
        return counts


@dataclass(slots=True)
class RepoScan:
    """Complete structural scan result of a repository."""

    root_path: str
    repo_name: str
    tree_text: str
    files: list[FileInfo]
    modules: list[ModuleGroup]
    metadata_files: dict[str, str] = field(default_factory=dict)
    language_stats: dict[str, int] = field(default_factory=dict)
    skipped_files: int = 0
