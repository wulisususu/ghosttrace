# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Inject GT-F001 into the authorized lab repository (run on the lab host by the runner).

Usage: python faults/GT-F001/inject.py --lab-repo /srv/lab/target-repo
Prints the faulty commit SHA. The runner then rebuilds the labelled container.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ghosttrace.lab.repository import LabRepo


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lab-repo", required=True, type=Path)
    args = parser.parse_args()
    repo = LabRepo(args.lab_repo)
    patch = (Path(__file__).parent / "fault.patch").read_text()
    print(repo.commit_patch(patch, "lab fault GT-F001"))


if __name__ == "__main__":
    main()
