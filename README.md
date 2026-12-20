# docgen — Automated Codebase Documentation Generator

An LLM-powered CLI tool that parses repository structures, extracts code symbols via AST/regex analysis, and automatically generates clear, human-readable Markdown documentation.

## Features

- **Gitignore-Aware Repository Scanner**: Walks repositories while respecting `.gitignore`, ignoring build artifacts, lockfiles, and binary assets, and builds an ASCII directory tree.
- **AST & Multi-Language Symbol Extraction**:
  - Uses Python's `ast` module to extract classes, methods, functions, type annotations, decorators, docstrings, and imports.
  - Includes lightweight regex symbol extraction for TypeScript, JavaScript, Go, Rust, Java, and C#.
- **Multi-Backend LLM Support**:
  - **Google Gemini** (default, using `google-genai` Interactions API with `gemini-4-hydrogen`).
  - **OpenAI-Compatible / Ollama** (zero-dependency HTTP client via `--provider openai-compat`).
  - **Dry-Run Mode** (`--provider dry-run`) for offline structural previews and CI checks.
- **Structured Multi-File or Single-File Output**:
  - Generates `overview.md` (with architecture & Mermaid diagram), `modules/<module>.md`, deterministic `api-reference.md`, and `SUMMARY.md` index — or a single `DOCUMENTATION.md` via `--single-file`.
- **Incremental Caching**: Tracks content hashes in `.docgen-cache.json` so unchanged modules are skipped on subsequent runs (override with `--force`).

## Installation

```bash
pip install -e .
```

Or run directly with `PYTHONPATH=src python -m docgen`.

## Quick Start

### 1. Launch the Live Web Studio

```bash
python -m docgen serve --port 8000
```

Then open **http://127.0.0.1:8000** in your browser to scan local repositories or public GitHub URLs, preview rendered Markdown & Mermaid diagrams, and download generated docs as `.zip`.

### 2. Scan a repository (offline CLI)

```bash
docgen scan /path/to/repo
```

### 2. Generate documentation with Gemini

Set your API key:

```powershell
$env:GEMINI_API_KEY="your-api-key"
docgen generate /path/to/repo -o docs
```

### 3. Generate with a local Ollama or OpenAI-compatible server

```bash
docgen generate /path/to/repo --provider openai-compat --base-url http://localhost:11434/v1 --model qwen2.5-coder
```

### 4. Offline Dry-Run Preview

```bash
docgen generate /path/to/repo --provider dry-run -o docs-preview
```

## Project Structure

```text
├── pyproject.toml
├── README.md
├── src/
│   └── docgen/
│       ├── __init__.py
│       ├── __main__.py
│       ├── cli.py          # CLI entry point (scan & generate)
│       ├── generator.py    # Prompt builders, caching, and Markdown output
│       ├── llm.py          # Gemini, OpenAI-compat, and dry-run clients
│       ├── models.py       # Dataclasses for RepoScan, ModuleGroup, FileInfo, SymbolInfo
│       ├── parser.py       # Python AST & multi-language regex symbol parser
│       ├── remote.py       # Public GitHub archive downloader
│       ├── scanner.py      # Gitignore-aware repo walker & ASCII tree builder
│       └── web.py          # Live HTTP server & interactive web UI
└── tests/
    └── test_docgen.py      # Unit & integration tests
```

## Running Tests

```bash
python -m unittest discover -s tests -v
```
