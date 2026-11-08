# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Bind-mount policy of the hardened sandbox (no Docker needed: pure argument building).

Regression for the remote-CI failure where every host path starting with ``/home``
was refused, so a checkout in ``/home/runner/work/...`` could not mount its own
attack suite. The policy must judge normalised paths against an explicit deny
list plus an allow-listed test directory, and must still refuse traversal,
symlink escapes, sockets, home directories and credential locations.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest

from ghosttrace.runner.executors import docker as d

pytestmark = [pytest.mark.security]


def _args(host: str, roots: tuple[str | Path, ...], target: str = "/checks/x") -> list[str]:
    return d.hardened_run_args(name="n", image="img", network="net", env={}, limits=d.SandboxLimits(), labels={},
                               read_only_mounts={host: target}, mount_roots=roots)


@pytest.fixture
def ci_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A HOME laid out like a GitHub Actions runner: $HOME/work/<repo>/<repo>/..."""

    home = tmp_path / "runner"
    suite = home / "work" / "ghosttrace" / "ghosttrace" / "deploy" / "lab-host" / "attack-tests"
    suite.mkdir(parents=True)
    (suite / "test_sandbox_escape.py").write_text("def test_x():\n    pass\n")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return home


def test_checkout_under_home_is_mountable_from_its_allowlisted_suite_dir(ci_home: Path) -> None:
    suite = ci_home / "work" / "ghosttrace" / "ghosttrace" / "deploy" / "lab-host" / "attack-tests"
    args = _args(str(suite), (suite,))
    assert f"type=bind,src={suite.resolve()},dst=/checks/x,readonly" in args


def test_home_directory_and_its_ancestors_are_refused_even_if_allowlisted(ci_home: Path) -> None:
    for host in (ci_home, ci_home.parent):
        with pytest.raises(ValueError, match="home directory"):
            _args(str(host), (host,))


def test_real_home_root_and_user_homes_are_refused() -> None:
    if Path("/home").is_dir():
        with pytest.raises(ValueError, match="home directory"):
            _args("/home", ("/home",))
    with pytest.raises(ValueError, match="filesystem root"):
        _args("/", ("/",))


@pytest.mark.parametrize("host", ["/etc", "/opt/../etc", "/usr/bin/../../etc/", "/proc/self", "/var/run"])
def test_protected_system_paths_are_refused_after_normalisation(host: str) -> None:
    with pytest.raises(ValueError, match="protected system path"):
        _args(host, ("/",))


def test_dotdot_traversal_out_of_the_allowlisted_dir_is_refused(tmp_path: Path) -> None:
    allowed = tmp_path / "suite"
    other = tmp_path / "other"
    allowed.mkdir()
    other.mkdir()
    with pytest.raises(ValueError, match="outside the allow-listed"):
        _args(f"{allowed}/../other", (allowed,))


def test_symlink_from_allowlisted_dir_to_a_protected_path_is_refused(tmp_path: Path) -> None:
    allowed = tmp_path / "suite"
    allowed.mkdir()
    (allowed / "escape").symlink_to("/etc", target_is_directory=True)
    with pytest.raises(ValueError, match="protected system path /etc"):
        _args(str(allowed / "escape"), (allowed,))


def test_symlink_to_a_sibling_outside_the_allowlist_is_refused(tmp_path: Path) -> None:
    allowed = tmp_path / "suite"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (allowed / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="outside the allow-listed"):
        _args(str(allowed / "link"), (allowed,))


def test_sockets_are_refused(tmp_path: Path) -> None:
    allowed = tmp_path / "s"
    allowed.mkdir()
    path = allowed / "docker.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(path))
        with pytest.raises(ValueError, match="sockets"):
            _args(str(path), (allowed,))
    finally:
        server.close()
    with pytest.raises(ValueError):
        _args("/var/run/docker.sock", ("/var/run",))


def test_credential_locations_are_refused(tmp_path: Path) -> None:
    allowed = tmp_path / "suite"
    (allowed / ".ssh").mkdir(parents=True)
    with pytest.raises(ValueError, match="credential location"):
        _args(str(allowed / ".ssh"), (allowed,))
    with pytest.raises(ValueError, match="contains credential entries"):
        _args(str(allowed), (allowed,))
    env_dir = tmp_path / "with-env"
    env_dir.mkdir()
    (env_dir / ".env").write_text("X=1\n")
    with pytest.raises(ValueError, match=r"\.env"):
        _args(str(env_dir), (env_dir,))


@pytest.mark.parametrize("host", ["relative/dir", "", "/nonexistent-ghosttrace-path-0f3a"])
def test_relative_empty_or_missing_paths_are_refused(host: str) -> None:
    with pytest.raises(ValueError, match="refusing to mount"):
        _args(host, ("/tmp",))  # noqa: S108


def test_mount_option_injection_is_refused(tmp_path: Path) -> None:
    evil = tmp_path / "a,readonly=false"
    evil.mkdir()
    with pytest.raises(ValueError, match="--mount options"):
        _args(str(evil), (tmp_path,))
    good = tmp_path / "ok"
    good.mkdir()
    for target in ("relative", "/checks/../etc", "/checks/x,readonly=false", "/"):
        with pytest.raises(ValueError, match="mount target"):
            _args(str(good), (good,), target=target)


def test_no_allowlist_or_an_over_broad_allowlist_grants_nothing(tmp_path: Path) -> None:
    target = tmp_path / "t"
    target.mkdir()
    with pytest.raises(ValueError, match="no allow-listed mount roots"):
        _args(str(target), ())
    with pytest.raises(ValueError, match="outside the allow-listed"):
        _args(str(target), ("/",))
    with pytest.raises(ValueError, match="outside the allow-listed"):
        _args(str(target), ("relative",))


def test_no_mounts_needs_no_allowlist() -> None:
    args = d.hardened_run_args(name="n", image="img", network="net", env={}, limits=d.SandboxLimits(), labels={})
    assert "--mount" not in args


def test_attack_script_mounts_its_suite_from_wherever_the_repo_is_checked_out() -> None:
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("sandbox_attack_tests_policy", root / "scripts" / "sandbox_attack_tests.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    suite = " ".join(module.plan("p1")["suite"][0])
    expected = os.path.realpath(root / "deploy" / "lab-host" / "attack-tests")
    assert f"src={expected},dst=/checks/attack,readonly" in suite
