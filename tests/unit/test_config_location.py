# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Where a refused address is declared (spec ``mcp-config-repair``, requirement 1)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from ghosttrace.diagnosis.config_location import (
    address_needles,
    candidate_files,
    locate_declaration,
)

WIRING = "# service wiring\nAPI_URL=http://billing:9000\nQUEUE_URL=http://queue:7001/q\n"


def target(root: Path, allowed: list[str], *, lab: Path | None = None, deny: list[str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(name="t", code_ref=str(root), allowed_paths=allowed, lab_repo_path=str(lab) if lab else None,
                           repair_scope={"deny_globs": deny if deny is not None else ["**/.env*", "**/*.lock"]})


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy/wiring.env").write_text(WIRING, encoding="utf-8")
    (tmp_path / "deploy/.env.local").write_text("API_URL=http://billing:9000\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/app.py").write_text('URL = "http://billing:9000"\n', encoding="utf-8")
    return tmp_path


def test_needles_are_host_and_port() -> None:
    assert address_needles(["http://billing:9000", "queue:7001", "https://x.example/p", "http://billing:9000/a"]) == [
        "billing:9000", "queue:7001"]
    assert address_needles(["not a url:port"]) == []


def test_the_declaring_line_is_found(tree: Path) -> None:
    loc = locate_declaration(target(tree, ["deploy/wiring.env", "src/"]), ["http://billing:9000"])
    assert loc == {"file": "deploy/wiring.env", "line": 2, "function": None, "authorized": True,
                   "matched": "billing:9000", "source": "config_declaration", "repository": "t"}


def test_directories_python_and_denied_files_are_never_searched(tree: Path) -> None:
    t = target(tree, ["src/", "src/app.py", "deploy/.env.local", "../outside.env", "/etc/hosts"])
    assert candidate_files(t) == []
    assert locate_declaration(t, ["http://billing:9000"]) is None


def test_an_address_declared_nowhere_gives_no_location(tree: Path) -> None:
    assert locate_declaration(target(tree, ["deploy/wiring.env"]), ["http://billing:9999"]) is None
    # Comments never count as a declaration.
    assert locate_declaration(target(tree, ["deploy/wiring.env"]), ["service:1"]) is None


def test_symlinked_config_is_not_read(tree: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    secret = tmp_path_factory.mktemp("outside") / "s.env"
    secret.write_text("API_URL=http://billing:9000\n", encoding="utf-8")
    (tree / "deploy/linked.env").symlink_to(secret)
    assert locate_declaration(target(tree, ["deploy/linked.env"]), ["http://billing:9000"]) is None


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True)


def test_the_lab_repository_head_wins_over_the_code_reference(tree: Path, tmp_path: Path) -> None:
    """The deployed configuration (lab HEAD) carries the fault; the pristine code reference does not."""

    lab = tmp_path / "lab"
    (lab / "deploy").mkdir(parents=True)
    (lab / "deploy/wiring.env").write_text(WIRING.replace("billing:9000", "billing:9099"), encoding="utf-8")
    git(lab, "init", "-q")
    git(lab, "add", "-A")
    git(lab, "commit", "-qm", "faulty wiring")
    t = target(tree, ["deploy/wiring.env"], lab=lab)
    assert locate_declaration(t, ["http://billing:9099"])["line"] == 2  # type: ignore[index]
    assert locate_declaration(t, ["http://billing:9000"]) is None
