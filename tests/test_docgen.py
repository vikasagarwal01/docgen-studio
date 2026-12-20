"""Unit and integration tests for docgen."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from docgen.cli import main
from docgen.generator import generate_documentation
from docgen.llm import DryRunClient
from docgen.parser import detect_language, parse_file_symbols
from docgen.remote import is_github_url
from docgen.scanner import scan_repository
from docgen.web import make_handler


class TestParser(unittest.TestCase):
    def test_python_ast_extraction(self) -> None:
        code = '''"""Module level doc."""

import os
from pathlib import Path

class Greeter:
    """Says hello."""

    def greet(self, name: str) -> str:
        """Return greeting."""
        return f"Hello, {name}"

async def fetch_data(url: str) -> dict:
    return {}
'''
        symbols, imports, module_doc = parse_file_symbols(code, "Python")
        self.assertEqual(module_doc, "Module level doc.")
        self.assertEqual(imports, ["os", "pathlib (Path)"])
        self.assertEqual(len(symbols), 2)

        cls = symbols[0]
        self.assertEqual(cls.kind, "class")
        self.assertEqual(cls.name, "Greeter")
        self.assertEqual(cls.docstring, "Says hello.")
        self.assertEqual(len(cls.children), 1)
        self.assertEqual(cls.children[0].name, "greet")
        self.assertIn("-> str", cls.children[0].signature)

        fn = symbols[1]
        self.assertEqual(fn.kind, "async_function")
        self.assertEqual(fn.name, "fetch_data")

    def test_python_syntax_error_resilience(self) -> None:
        symbols, imports, doc = parse_file_symbols("def broken(:\n", "Python")
        self.assertEqual(symbols, [])
        self.assertEqual(imports, [])
        self.assertEqual(doc, "")

    def test_typescript_and_go_regex_extraction(self) -> None:
        ts_code = """
export interface User { id: string; }
export class UserService {}
export async function loadUser(id: string) {}
"""
        ts_syms, _, _ = parse_file_symbols(ts_code, "TypeScript")
        ts_names = [s.name for s in ts_syms]
        self.assertIn("User", ts_names)
        self.assertIn("UserService", ts_names)
        self.assertIn("loadUser", ts_names)

        go_code = """
package main
type Server struct {}
func (s *Server) Start(port int) error { return nil }
"""
        go_syms, _, _ = parse_file_symbols(go_code, "Go")
        go_names = [s.name for s in go_syms]
        self.assertIn("Server", go_names)
        self.assertIn("Start", go_names)

    def test_detect_language(self) -> None:
        self.assertEqual(detect_language(Path("app.py")), "Python")
        self.assertEqual(detect_language(Path("index.tsx")), "TypeScript")
        self.assertEqual(detect_language(Path("Dockerfile")), "Dockerfile")


class TestScannerAndGenerator(unittest.TestCase):
    def _create_sample_repo(self, root: Path) -> None:
        (root / ".gitignore").write_text("*.log\nignored_dir/\n", encoding="utf-8")
        (root / "README.md").write_text("# Sample App\nA test repo.\n", encoding="utf-8")
        (root / "debug.log").write_text("should be ignored", encoding="utf-8")
        (root / "ignored_dir").mkdir()
        (root / "ignored_dir" / "secret.py").write_text("x = 1", encoding="utf-8")

        pkg = root / "src" / "app"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text('"""App package."""\n', encoding="utf-8")
        (pkg / "core.py").write_text(
            'def add(a: int, b: int) -> int:\n    """Add two numbers."""\n    return a + b\n',
            encoding="utf-8",
        )

    def test_scan_respects_gitignore_and_groups_modules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sample"
            repo.mkdir()
            self._create_sample_repo(repo)

            scan = scan_repository(repo)
            rel_paths = {f.rel_path for f in scan.files}
            self.assertIn("README.md", rel_paths)
            self.assertIn("src/app/core.py", rel_paths)
            self.assertNotIn("debug.log", rel_paths)
            self.assertNotIn("ignored_dir/secret.py", rel_paths)

            mod_names = {m.name for m in scan.modules}
            self.assertEqual(mod_names, {"root", "src/app"})
            self.assertIn("core.py", scan.tree_text)

    def test_generate_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sample"
            repo.mkdir()
            self._create_sample_repo(repo)
            out_dir = Path(tmp) / "docs"

            scan = scan_repository(repo)
            client = DryRunClient()

            res1 = generate_documentation(scan, client, out_dir)
            self.assertTrue((out_dir / "overview.md").is_file())
            self.assertTrue((out_dir / "api-reference.md").is_file())
            self.assertTrue((out_dir / "SUMMARY.md").is_file())
            self.assertTrue((out_dir / "modules" / "src-app.md").is_file())
            self.assertEqual(len(res1.cached_files), 0)

            api_ref = (out_dir / "api-reference.md").read_text(encoding="utf-8")
            self.assertIn("def add(a: int, b: int) -> int", api_ref)

            # Second run should hit cache for overview and modules
            res2 = generate_documentation(scan, client, out_dir)
            self.assertGreaterEqual(len(res2.cached_files), 2)

            # Force run should regenerate all
            res3 = generate_documentation(scan, client, out_dir, force=True)
            self.assertEqual(len(res3.cached_files), 0)

    def test_single_file_mode_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sample"
            repo.mkdir()
            self._create_sample_repo(repo)
            out_dir = Path(tmp) / "single_docs"

            exit_scan = main(["scan", str(repo)])
            self.assertEqual(exit_scan, 0)

            exit_gen = main(
                ["generate", str(repo), "-o", str(out_dir), "--provider", "dry-run", "--single-file"]
            )
            self.assertEqual(exit_gen, 0)
            single_doc = out_dir / "DOCUMENTATION.md"
            self.assertTrue(single_doc.is_file())
            text = single_doc.read_text(encoding="utf-8")
            self.assertIn("API & Symbol Reference", text)


class TestWebAndRemote(unittest.TestCase):
    def test_is_github_url(self) -> None:
        self.assertTrue(is_github_url("https://github.com/octocat/Hello-World"))
        self.assertTrue(is_github_url("https://github.com/octocat/Hello-World.git"))
        self.assertFalse(is_github_url("C:/Users/DELL/Documents/Project"))

    def test_web_server_endpoints(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(str(repo_root)))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(f"{base}/api/health", timeout=5) as resp:
                health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "ok")

            scan_req = urllib.request.Request(
                f"{base}/api/scan",
                data=json.dumps({"repo": str(repo_root)}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(scan_req, timeout=10) as resp:
                scan_data = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(scan_data["file_count"], 5)

            gen_req = urllib.request.Request(
                f"{base}/api/generate",
                data=json.dumps({"repo": str(repo_root), "provider": "dry-run"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(gen_req, timeout=15) as resp:
                gen_data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("overview.md", gen_data["files"])
                self.assertIn("api-reference.md", gen_data["files"])

            dl_req = urllib.request.Request(
                f"{base}/api/download",
                data=json.dumps({"files": gen_data["files"]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(dl_req, timeout=10) as resp:
                with zipfile.ZipFile(io.BytesIO(resp.read())) as zf:
                    self.assertIn("overview.md", zf.namelist())
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
