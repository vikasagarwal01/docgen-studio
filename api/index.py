"""Vercel Serverless Function entrypoint for docgen Live Studio."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from docgen.web import make_handler  # noqa: E402

_DocgenHandler = make_handler(default_repo="https://github.com/octocat/Hello-World")


class handler(_DocgenHandler):
    """Vercel Python serverless entrypoint."""

