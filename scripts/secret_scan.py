#!/usr/bin/env python3
"""Fail CI if high-confidence secrets appear in the working tree.

This is a backup to gitleaks and uses only the Python stdlib. It ignores
documentation of the built-in GITHUB_TOKEN name (not a secret value).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "site",
    "node_modules",
}
SKIP_SUFFIXES = {".db", ".sqlite", ".png", ".jpg", ".woff", ".woff2", ".pdf"}

PATTERNS = [
    ("pem_private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_pat", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b")),
    ("github_fine_grained", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("generic_bearer", re.compile(r"\bBearer [A-Za-z0-9\-._~+/]{24,}\b")),
    ("openai_sk", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
]


def should_skip(path: Path) -> bool:
    if path.suffix.lower() in SKIP_SUFFIXES:
        return True
    return any(part in SKIP_DIRS for part in path.parts)


def main() -> int:
    hits: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or should_skip(path.relative_to(ROOT)):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for name, pattern in PATTERNS:
            for match in pattern.finditer(text):
                snippet = match.group(0)
                if snippet == "GITHUB_TOKEN" or "secrets.GITHUB_TOKEN" in snippet:
                    continue
                rel = path.relative_to(ROOT)
                hits.append(f"{rel}: {name}: {snippet[:16]}…")
    if hits:
        print("Secret scan FAILED:")
        print("\n".join(hits))
        return 1
    print("Secret scan OK (no high-confidence secret patterns).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
