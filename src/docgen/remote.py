"""Remote repository fetcher (GitHub archive download without requiring git)."""

from __future__ import annotations

import io
import re
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

_GITHUB_URL_RE = re.compile(
    r"^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/tree/([A-Za-z0-9_./-]+))?/?$"
)


def is_github_url(target: str) -> bool:
    """Return True if target looks like a GitHub repository URL."""
    return bool(_GITHUB_URL_RE.match(target.strip()))


def fetch_github_repo(url: str, dest_dir: str | Path, timeout_seconds: int = 30) -> Path:
    """Download and safely extract a public GitHub repository zipball into dest_dir."""
    match = _GITHUB_URL_RE.match(url.strip())
    if not match:
        raise ValueError(f"Unsupported GitHub repository URL: {url}")

    owner, repo, branch = match.group(1), match.group(2), match.group(3)
    branches_to_try = [branch] if branch else ["main", "master"]

    archive_bytes: bytes | None = None
    last_error: Exception | None = None

    for ref in branches_to_try:
        archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{ref}.zip"
        req = urllib.request.Request(
            archive_url,
            headers={"User-Agent": "docgen/0.1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                archive_bytes = resp.read()
                break
        except (urllib.error.HTTPError, urllib.error.URLError) as exc:
            last_error = exc

    if archive_bytes is None:
        raise RuntimeError(
            f"Could not download GitHub repository {owner}/{repo}: {last_error}"
        )

    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        for member in zf.infolist():
            target_path = (dest / member.filename).resolve()
            # Guard against Zip Slip path traversal
            if not str(target_path).startswith(str(dest)):
                raise RuntimeError(f"Unsafe archive entry path: {member.filename}")
        zf.extractall(dest)

    # GitHub zipballs contain a single top-level `<repo>-<branch>` directory
    subdirs = [p for p in dest.iterdir() if p.is_dir()]
    return subdirs[0] if len(subdirs) == 1 else dest
