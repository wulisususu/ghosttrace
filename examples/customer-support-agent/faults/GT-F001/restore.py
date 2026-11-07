# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Idempotently restore the lab repository to a baseline tree (history kept).

Usage: python faults/GT-F001/restore.py --lab-repo /srv/lab/target-repo --baseline <sha>
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ghosttrace.lab.repository import LabRepo


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lab-repo", required=True, type=Path)
    parser.add_argument("--baseline", required=True)
    args = parser.parse_args()
    print(LabRepo(args.lab_repo).restore_tree(args.baseline, "lab restore GT-F001"))


if __name__ == "__main__":
    main()
