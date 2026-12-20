"""Command-line interface for the Automated Codebase Documentation Generator."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from docgen import __version__
from docgen.generator import generate_documentation
from docgen.llm import create_llm_client
from docgen.scanner import scan_repository
from docgen.web import serve


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docgen",
        description="Automated Codebase Documentation Generator powered by LLMs.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # `docgen scan`
    scan_cmd = subparsers.add_parser(
        "scan",
        help="Scan a repository and print its structure, languages, and extracted symbols.",
    )
    scan_cmd.add_argument("repo_path", help="Path to the target repository.")
    scan_cmd.add_argument(
        "--max-files", type=int, default=200, help="Maximum number of files to parse."
    )
    scan_cmd.add_argument(
        "--ignore",
        action="append",
        default=[],
        help="Additional glob patterns to ignore (can be passed multiple times).",
    )

    # `docgen generate`
    gen_cmd = subparsers.add_parser(
        "generate",
        help="Parse a repository and generate Markdown documentation using an LLM.",
    )
    gen_cmd.add_argument("repo_path", help="Path to the target repository.")
    gen_cmd.add_argument(
        "-o",
        "--output",
        default="docs",
        help="Output directory for generated documentation (default: docs).",
    )
    gen_cmd.add_argument(
        "--provider",
        choices=["gemini", "openai-compat", "dry-run"],
        default="gemini",
        help="LLM provider backend (default: gemini).",
    )
    gen_cmd.add_argument(
        "--model",
        default=None,
        help="Model name (defaults to gemini-4-hydrogen for Gemini).",
    )
    gen_cmd.add_argument(
        "--api-key",
        default=None,
        help="API key (defaults to GEMINI_API_KEY or OPENAI_API_KEY env var).",
    )
    gen_cmd.add_argument(
        "--base-url",
        default=None,
        help="Base URL for openai-compat provider (e.g., http://localhost:11434/v1).",
    )
    gen_cmd.add_argument(
        "--max-files", type=int, default=200, help="Maximum number of files to parse."
    )
    gen_cmd.add_argument(
        "--max-context-chars",
        type=int,
        default=45000,
        help="Maximum character budget per LLM prompt (default: 45000).",
    )
    gen_cmd.add_argument(
        "--ignore",
        action="append",
        default=[],
        help="Additional glob patterns to ignore (can be passed multiple times).",
    )
    gen_cmd.add_argument(
        "--force",
        action="store_true",
        help="Ignore cached hashes and regenerate all documentation.",
    )
    gen_cmd.add_argument(
        "--single-file",
        action="store_true",
        help="Combine all documentation into a single DOCUMENTATION.md file.",
    )

    # `docgen serve`
    serve_cmd = subparsers.add_parser(
        "serve",
        help="Launch the live docgen web UI and API server.",
    )
    serve_cmd.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1).",
    )
    serve_cmd.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port to listen on (default: 8000).",
    )
    serve_cmd.add_argument(
        "--repo",
        default=".",
        help="Default repository path shown in the web UI (default: current directory).",
    )

    return parser


def _cmd_scan(args: argparse.Namespace) -> int:
    scan = scan_repository(
        args.repo_path,
        max_files=args.max_files,
        extra_ignores=args.ignore,
        include_content=False,
    )
    print(f"Repository: {scan.repo_name} ({scan.root_path})")
    print(f"Files parsed: {len(scan.files)} (skipped: {scan.skipped_files})")
    print("Languages:")
    for lang, count in scan.language_stats.items():
        print(f"  - {lang}: {count}")
    print("\nDirectory Tree:")
    print(scan.tree_text)
    print("\nModules:")
    for mod in scan.modules:
        sym_count = sum(len(f.symbols) for f in mod.files)
        print(
            f"  - {mod.name}: {len(mod.files)} file(s), "
            f"{mod.total_lines} lines, {sym_count} top-level symbol(s)"
        )
    return 0


def _cmd_generate(args: argparse.Namespace) -> int:
    scan = scan_repository(
        args.repo_path,
        max_files=args.max_files,
        extra_ignores=args.ignore,
        include_content=True,
    )
    client = create_llm_client(
        provider=args.provider,
        model=args.model,
        api_key=args.api_key,
        base_url=args.base_url,
    )
    out_dir = Path(args.output)
    result = generate_documentation(
        scan,
        client,
        out_dir,
        force=args.force,
        single_file=args.single_file,
        max_context_chars=args.max_context_chars,
    )
    print(f"Documentation written to: {result.output_dir}")
    print(f"Generated: {len(result.generated_files)} file(s)")
    for path in result.generated_files:
        print(f"  + {path}")
    if result.cached_files:
        print(f"Unchanged (cached): {len(result.cached_files)} file(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "scan":
            return _cmd_scan(args)
        if args.command == "generate":
            return _cmd_generate(args)
        if args.command == "serve":
            serve(
                host=args.host,
                port=args.port,
                default_repo=str(Path(args.repo).resolve()),
            )
            return 0
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
