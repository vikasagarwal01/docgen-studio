"""Live web server and interactive UI for docgen."""

from __future__ import annotations

import io
import json
import os
import tempfile
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from docgen import __version__
from docgen.generator import generate_documentation
from docgen.llm import create_llm_client
from docgen.remote import fetch_github_repo, is_github_url
from docgen.scanner import scan_repository

_INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>docgen — Automated Codebase Documentation Generator</title>
  <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.min.js"></script>
  <style>
    :root {
      --bg: #0b0f19;
      --surface: #131926;
      --surface-2: #1b2336;
      --border: #263147;
      --text: #e6edf7;
      --muted: #93a4c3;
      --accent: #6366f1;
      --accent-hover: #818cf8;
      --ok: #10b981;
      --err: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 16px 28px;
      border-bottom: 1px solid var(--border);
      background: var(--surface);
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      font-weight: 700;
      font-size: 1.15rem;
    }
    .badge {
      font-size: 0.75rem;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(99, 102, 241, 0.18);
      color: #a5b4fc;
      border: 1px solid rgba(99, 102, 241, 0.35);
    }
    .container {
      max-width: 1320px;
      margin: 0 auto;
      padding: 24px;
      display: grid;
      gap: 20px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px;
    }
    .form-grid {
      display: grid;
      grid-template-columns: 2fr 1fr 1fr;
      gap: 14px;
    }
    .form-grid-2 {
      display: grid;
      grid-template-columns: 1fr 1fr auto;
      gap: 14px;
      margin-top: 12px;
      align-items: end;
    }
    @media (max-width: 900px) {
      .form-grid, .form-grid-2 { grid-template-columns: 1fr; }
    }
    label {
      display: block;
      font-size: 0.8rem;
      color: var(--muted);
      margin-bottom: 6px;
      font-weight: 600;
    }
    input, select {
      width: 100%;
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      font-size: 0.92rem;
    }
    input:focus, select:focus {
      outline: none;
      border-color: var(--accent);
    }
    .actions {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
    }
    button {
      padding: 10px 16px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      font-weight: 600;
      cursor: pointer;
      font-size: 0.9rem;
      transition: 0.15s ease;
    }
    button:hover:not(:disabled) { border-color: var(--accent); }
    button.primary {
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }
    button.primary:hover:not(:disabled) { background: var(--accent-hover); }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    .status {
      margin-top: 12px;
      font-size: 0.88rem;
      color: var(--muted);
    }
    .status.error { color: var(--err); }
    .status.ok { color: var(--ok); }
    .stats-row {
      display: flex;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }
    .stat-pill {
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 14px;
      font-size: 0.85rem;
    }
    .stat-pill strong { color: #fff; }
    .workspace {
      display: grid;
      grid-template-columns: 320px 1fr;
      gap: 20px;
      min-height: 520px;
    }
    @media (max-width: 960px) {
      .workspace { grid-template-columns: 1fr; }
    }
    .sidebar {
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .file-list {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .file-btn {
      text-align: left;
      padding: 8px 12px;
      font-size: 0.85rem;
      border-radius: 6px;
      background: transparent;
      border: 1px solid transparent;
    }
    .file-btn.active {
      background: rgba(99, 102, 241, 0.18);
      border-color: rgba(99, 102, 241, 0.45);
      color: #c7d2fe;
    }
    pre.tree {
      margin: 0;
      padding: 12px;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 0.78rem;
      overflow: auto;
      max-height: 300px;
      color: #cbd5e1;
    }
    .viewer-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding-bottom: 12px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 16px;
    }
    .markdown-body {
      overflow-x: auto;
      font-size: 0.94rem;
    }
    .markdown-body pre {
      background: var(--bg);
      border: 1px solid var(--border);
      padding: 12px;
      border-radius: 8px;
      overflow-x: auto;
    }
    .markdown-body code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.86em;
    }
    .markdown-body blockquote {
      margin: 12px 0;
      padding: 8px 14px;
      border-left: 3px solid var(--accent);
      background: var(--surface-2);
      border-radius: 0 6px 6px 0;
    }
    .raw-box {
      width: 100%;
      min-height: 440px;
      background: var(--bg);
      color: #cbd5e1;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px;
      font-family: ui-monospace, Consolas, monospace;
      font-size: 0.85rem;
      white-space: pre-wrap;
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span>docgen</span>
      <span class="badge">Live Documentation Studio</span>
    </div>
    <span style="color: var(--muted); font-size: 0.85rem;">v__VERSION__</span>
  </header>

  <main class="container">
    <section class="card">
      <div class="form-grid">
        <div>
          <label for="repoInput">Local Repository Path or Public GitHub URL</label>
          <input id="repoInput" type="text" value="__DEFAULT_REPO__" placeholder="C:\path\to\repo or https://github.com/owner/repo" />
        </div>
        <div>
          <label for="providerSelect">LLM Provider</label>
          <select id="providerSelect">
            <option value="gemini">Google Gemini (gemini-4-hydrogen)</option>
            <option value="dry-run">Dry-Run (Offline Structural Preview)</option>
            <option value="openai-compat">OpenAI-Compatible / Ollama</option>
          </select>
        </div>
        <div>
          <label for="modelInput">Model</label>
          <input id="modelInput" type="text" value="gemini-4-hydrogen" placeholder="gemini-4-hydrogen" />
        </div>
      </div>

      <div class="form-grid-2">
        <div>
          <label for="apiKeyInput">API Key (optional if env var GEMINI_API_KEY / OPENAI_API_KEY is set)</label>
          <input id="apiKeyInput" type="password" placeholder="Paste API key (kept in memory only)" />
        </div>
        <div>
          <label for="baseUrlInput">Base URL (for OpenAI-Compatible / Ollama)</label>
          <input id="baseUrlInput" type="text" placeholder="http://localhost:11434/v1" />
        </div>
        <div class="actions">
          <button id="scanBtn" type="button">Scan Repository</button>
          <button id="genBtn" class="primary" type="button">Generate Docs</button>
        </div>
      </div>

      <div id="statusBar" class="status">Ready. Enter a local path or GitHub URL and click Scan or Generate.</div>
    </section>

    <section id="resultsSection" style="display:none;">
      <div id="statsRow" class="stats-row"></div>
      <div class="workspace">
        <aside class="sidebar">
          <div class="card">
            <label>Generated Documentation</label>
            <div id="fileList" class="file-list"></div>
          </div>
          <div class="card">
            <label>Repository Tree</label>
            <pre id="treeBox" class="tree"></pre>
          </div>
        </aside>

        <div class="card">
          <div class="viewer-header">
            <strong id="activeFileName">Select a document</strong>
            <div class="actions">
              <button id="toggleRawBtn" type="button">Raw Markdown</button>
              <button id="copyBtn" type="button">Copy</button>
              <button id="downloadZipBtn" class="primary" type="button">Download .zip</button>
            </div>
          </div>
          <div id="markdownView" class="markdown-body"></div>
          <pre id="rawView" class="raw-box" style="display:none;"></pre>
        </div>
      </div>
    </section>
  </main>

  <script>
    const repoInput = document.getElementById("repoInput");
    const providerSelect = document.getElementById("providerSelect");
    const modelInput = document.getElementById("modelInput");
    const apiKeyInput = document.getElementById("apiKeyInput");
    const baseUrlInput = document.getElementById("baseUrlInput");
    const scanBtn = document.getElementById("scanBtn");
    const genBtn = document.getElementById("genBtn");
    const statusBar = document.getElementById("statusBar");
    const resultsSection = document.getElementById("resultsSection");
    const statsRow = document.getElementById("statsRow");
    const treeBox = document.getElementById("treeBox");
    const fileList = document.getElementById("fileList");
    const activeFileName = document.getElementById("activeFileName");
    const markdownView = document.getElementById("markdownView");
    const rawView = document.getElementById("rawView");
    const toggleRawBtn = document.getElementById("toggleRawBtn");
    const copyBtn = document.getElementById("copyBtn");
    const downloadZipBtn = document.getElementById("downloadZipBtn");

    let currentFiles = {};
    let activeFile = null;
    let showRaw = false;

    if (window.mermaid) {
      mermaid.initialize({ startOnLoad: false, theme: "dark" });
    }

    providerSelect.addEventListener("change", () => {
      if (providerSelect.value === "gemini") modelInput.value = "gemini-4-hydrogen";
      else if (providerSelect.value === "dry-run") modelInput.value = "dry-run";
      else modelInput.value = "gpt-4o-mini";
    });

    function setStatus(msg, type = "") {
      statusBar.textContent = msg;
      statusBar.className = "status" + (type ? " " + type : "");
    }

    function renderStats(scan) {
      const langs = Object.entries(scan.language_stats || {})
        .map(([k, v]) => `${k}: ${v}`)
        .join(", ");
      statsRow.innerHTML = `
        <div class="stat-pill"><strong>Repo:</strong> ${scan.repo_name}</div>
        <div class="stat-pill"><strong>Files:</strong> ${scan.file_count}</div>
        <div class="stat-pill"><strong>Modules:</strong> ${scan.modules.length}</div>
        <div class="stat-pill"><strong>Languages:</strong> ${langs || "N/A"}</div>
      `;
      treeBox.textContent = scan.tree_text || "";
    }

    async function renderDocument(name) {
      activeFile = name;
      activeFileName.textContent = name;
      const content = currentFiles[name] || "";
      rawView.textContent = content;

      document.querySelectorAll(".file-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.file === name);
      });

      if (showRaw) {
        markdownView.style.display = "none";
        rawView.style.display = "block";
        return;
      }

      rawView.style.display = "none";
      markdownView.style.display = "block";

      if (window.marked) {
        markdownView.innerHTML = marked.parse(content);
        if (window.mermaid) {
          const blocks = markdownView.querySelectorAll("code.language-mermaid");
          for (const codeEl of blocks) {
            const pre = codeEl.parentElement;
            const div = document.createElement("div");
            div.className = "mermaid";
            div.textContent = codeEl.textContent;
            pre.replaceWith(div);
          }
          try { await mermaid.run({ nodes: markdownView.querySelectorAll(".mermaid") }); } catch (_) {}
        }
      } else {
        markdownView.textContent = content;
      }
    }

    function renderFileList(files) {
      currentFiles = files;
      fileList.innerHTML = "";
      const names = Object.keys(files);
      for (const name of names) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "file-btn";
        btn.dataset.file = name;
        btn.textContent = name;
        btn.addEventListener("click", () => renderDocument(name));
        fileList.appendChild(btn);
      }
      if (names.length > 0) {
        renderDocument(names.includes("overview.md") ? "overview.md" : names[0]);
      }
    }

    toggleRawBtn.addEventListener("click", () => {
      showRaw = !showRaw;
      toggleRawBtn.textContent = showRaw ? "Rendered View" : "Raw Markdown";
      if (activeFile) renderDocument(activeFile);
    });

    copyBtn.addEventListener("click", async () => {
      if (!activeFile || !currentFiles[activeFile]) return;
      await navigator.clipboard.writeText(currentFiles[activeFile]);
      setStatus(`Copied ${activeFile} to clipboard.`, "ok");
    });

    downloadZipBtn.addEventListener("click", async () => {
      if (Object.keys(currentFiles).length === 0) return;
      const resp = await fetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ files: currentFiles }),
      });
      if (!resp.ok) {
        setStatus("Failed to create zip archive.", "error");
        return;
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "documentation.zip";
      a.click();
      URL.revokeObjectURL(url);
    });

    scanBtn.addEventListener("click", async () => {
      scanBtn.disabled = true;
      genBtn.disabled = true;
      setStatus("Scanning repository structure and extracting symbols...");
      try {
        const resp = await fetch("/api/scan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ repo: repoInput.value.trim() }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Scan failed");
        resultsSection.style.display = "block";
        renderStats(data);
        renderFileList({ "api-reference.md": data.api_reference });
        setStatus(`Scanned ${data.file_count} files across ${data.modules.length} module(s).`, "ok");
      } catch (err) {
        setStatus(err.message, "error");
      } finally {
        scanBtn.disabled = false;
        genBtn.disabled = false;
      }
    });

    genBtn.addEventListener("click", async () => {
      scanBtn.disabled = true;
      genBtn.disabled = true;
      setStatus("Generating documentation (this may take a few seconds per module)...");
      try {
        const resp = await fetch("/api/generate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            repo: repoInput.value.trim(),
            provider: providerSelect.value,
            model: modelInput.value.trim() || null,
            api_key: apiKeyInput.value.trim() || null,
            base_url: baseUrlInput.value.trim() || null,
          }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Generation failed");
        resultsSection.style.display = "block";
        renderStats(data.scan);
        renderFileList(data.files);
        setStatus(`Generated ${Object.keys(data.files).length} documentation file(s) using ${data.model}.`, "ok");
      } catch (err) {
        setStatus(err.message, "error");
      } finally {
        scanBtn.disabled = false;
        genBtn.disabled = false;
      }
    });
  </script>
</body>
</html>
"""


def _resolve_repo_target(target: str, tmp_dir: str) -> Path:
    if not target:
        raise ValueError("Repository path or GitHub URL is required.")
    if is_github_url(target):
        return fetch_github_repo(target, tmp_dir)
    path = Path(target).expanduser().resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"Directory not found: {path}")
    return path


def _scan_payload(repo_target: str, max_files: int = 200) -> dict[str, Any]:
    from docgen.generator import build_api_reference

    with tempfile.TemporaryDirectory() as tmp:
        repo_path = _resolve_repo_target(repo_target, tmp)
        scan = scan_repository(repo_path, max_files=max_files, include_content=False)
        return {
            "repo_name": scan.repo_name,
            "file_count": len(scan.files),
            "skipped_files": scan.skipped_files,
            "language_stats": scan.language_stats,
            "tree_text": scan.tree_text,
            "modules": [
                {
                    "name": m.name,
                    "directory": m.directory,
                    "file_count": len(m.files),
                    "total_lines": m.total_lines,
                }
                for m in scan.modules
            ],
            "api_reference": build_api_reference(scan),
        }


def _generate_payload(body: dict[str, Any]) -> dict[str, Any]:
    repo_target = str(body.get("repo") or "").strip()
    provider = str(body.get("provider") or "gemini").strip()
    model = body.get("model") or None
    api_key = body.get("api_key") or None
    base_url = body.get("base_url") or None
    max_files = int(body.get("max_files") or 200)

    client = create_llm_client(
        provider=provider,
        model=model,
        api_key=api_key,
        base_url=base_url,
    )

    with tempfile.TemporaryDirectory() as tmp:
        repo_tmp = Path(tmp) / "repo"
        out_tmp = Path(tmp) / "docs"
        repo_path = _resolve_repo_target(repo_target, str(repo_tmp))
        scan = scan_repository(repo_path, max_files=max_files, include_content=True)
        generate_documentation(scan, client, out_tmp, force=True)

        files: dict[str, str] = {}
        for p in sorted(out_tmp.rglob("*.md")):
            rel = p.relative_to(out_tmp).as_posix()
            files[rel] = p.read_text(encoding="utf-8")

        return {
            "model": client.model,
            "scan": {
                "repo_name": scan.repo_name,
                "file_count": len(scan.files),
                "skipped_files": scan.skipped_files,
                "language_stats": scan.language_stats,
                "tree_text": scan.tree_text,
                "modules": [
                    {
                        "name": m.name,
                        "directory": m.directory,
                        "file_count": len(m.files),
                        "total_lines": m.total_lines,
                    }
                    for m in scan.modules
                ],
            },
            "files": files,
        }


def make_handler(default_repo: str) -> type[BaseHTTPRequestHandler]:
    """Create a request handler bound to a default repository path."""
    rendered_html = (
        _INDEX_HTML.replace("__VERSION__", __version__)
        .replace("__DEFAULT_REPO__", default_repo.replace('"', "&quot;"))
        .encode("utf-8")
    )

    class DocgenHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # Keep server logs concise
            print(f"[docgen-web] {self.address_string()} - {format % args}")

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}

        def _route_path(self) -> str:
            parsed = urlsplit(self.path)
            qs = parse_qs(parsed.query)
            if "__path" in qs and qs["__path"]:
                return "/" + qs["__path"][0].lstrip("/")
            return parsed.path

        def do_GET(self) -> None:
            route = self._route_path()
            if route in ("/", "/index.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(rendered_html)))
                self.end_headers()
                self.wfile.write(rendered_html)
                return
            if route == "/api/health":
                self._send_json(200, {"status": "ok", "version": __version__})
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            try:
                route = self._route_path()
                body = self._read_json()
                if route == "/api/scan":
                    repo = str(body.get("repo") or "").strip()
                    max_files = int(body.get("max_files") or 200)
                    self._send_json(200, _scan_payload(repo, max_files=max_files))
                    return
                if route == "/api/generate":
                    self._send_json(200, _generate_payload(body))
                    return
                if route == "/api/download":
                    files = body.get("files") or {}
                    buf = io.BytesIO()
                    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                        for name, content in files.items():
                            safe_name = name.lstrip("/").replace("..", "")
                            zf.writestr(safe_name, str(content))
                    raw_zip = buf.getvalue()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header(
                        "Content-Disposition", 'attachment; filename="documentation.zip"'
                    )
                    self.send_header("Content-Length", str(len(raw_zip)))
                    self.end_headers()
                    self.wfile.write(raw_zip)
                    return
                self._send_json(404, {"error": "Not found"})
            except (FileNotFoundError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                self._send_json(500, {"error": f"Internal error: {exc}"})

    return DocgenHandler


def serve(
    host: str = "127.0.0.1",
    port: int = 8000,
    default_repo: str | None = None,
) -> None:
    """Start the live docgen web server."""
    repo = default_repo or os.getcwd()
    handler_cls = make_handler(repo)
    server = ThreadingHTTPServer((host, port), handler_cls)
    print(f"docgen Live Studio running at http://{host}:{port}")
    print(f"Default repository: {repo}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down docgen server...")
    finally:
        server.server_close()
