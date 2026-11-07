#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Minimal secret scanner for tracked files (release gate, PRD §11.4).

Scans files tracked by git for high-confidence secret patterns. Test fixtures
use clearly fake tokens (``test-…``) which are allow-listed by pattern.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "openai_key": re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "github_token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "slack_token": re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    "bearer_literal": re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._\-]{24,}"),
}
ALLOW = re.compile(r"(test|fake|example|dummy|placeholder|REPLACE|CHANGE_ME)", re.IGNORECASE)
SKIP_SUFFIXES = {".png", ".jpg", ".gz", ".ico", ".woff", ".woff2", ".lock"}


def main() -> int:
    files = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    findings = []
    for name in files:
        path = ROOT / name
        if path.suffix in SKIP_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                window = text[max(0, match.start() - 40) : match.end() + 40]
                if ALLOW.search(window):
                    continue
                line = text.count("\n", 0, match.start()) + 1
                findings.append(f"{name}:{line}: {label}")
    for item in findings:
        print(item)
    print(f"secret scan: {len(findings)} finding(s) in {len(files)} tracked files")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
