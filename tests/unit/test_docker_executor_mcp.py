# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Docker executor: MCP tool-call replays (spec ``mcp-config-repair``, requirements 3 and 4).

Recorded ``docker``/``git`` stand-in, like ``test_docker_executor_stack.py``: these prove the
argument lists and sequencing only. Behaviour against a real Docker daemon is the lab run (task 7).
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from ghosttrace.runner.executors import docker as d
from tests.unit.test_docker_executor_stack import SHA, FakeDocker, ctx, executor, job, no_sleep  # noqa: F401

pytestmark = [pytest.mark.security]

LAB_ENV = ("# wiring\nSUPPORT_ORDER_API_URL=http://order-api:8199\nSUPPORT_MCP_URL=http://order-mcp:8102/mcp\n"
           "NOT_SUPPORT=x\nSUPPORT_lower=y\n")
TOOL = {"kind": "mcp_tool", "service": "order-mcp", "tool": "track_shipping",
        "arguments": {"order_id": 1001, "customer_key": "demo-ada"}, "identity_ref": "seed:demo-ada"}
MANIFEST = {"source_commit": SHA, "runs": 2, "input": TOOL,
            "expected_failure": {"route": "mcp:track_shipping", "exception_type": "connection_refused"}}


class McpDocker(FakeDocker):
    def __init__(self, *, mcp_ok: bool = False, mcp_ready: bool = True, **kw: Any) -> None:
        super().__init__(**kw)
        self.mcp_ok, self.mcp_ready = mcp_ok, mcp_ready

    async def __call__(self, args: list[str], **kw: Any) -> tuple[int, str]:  # type: ignore[override]
        if args[:3] == ["git", "worktree", "add"]:
            dest = Path(args[4])
            (dest / "deploy").mkdir(parents=True)
            (dest / "deploy" / "lab.env").write_text(LAB_ENV, encoding="utf-8")
        if len(args) > 2 and args[1] == "exec" and "socket" in " ".join(args):
            self.calls.append(list(args))
            return (0, "") if self.mcp_ready else (1, "refused")
        if len(args) > 1 and args[1] == "run" and "support_target.client.mcp_probe" in args:
            self.calls.append(list(args))
            out = {"route": "mcp:track_shipping", "ok": self.mcp_ok,
                   "error_class": None if self.mcp_ok else "connection_refused"}
            return (0 if self.mcp_ok else 2), json.dumps(out)
        return await super().__call__(args, **kw)


def test_lab_env_vars_keep_only_support_settings() -> None:
    assert d.lab_env_vars(LAB_ENV) == {"SUPPORT_ORDER_API_URL": "http://order-api:8199",
                                       "SUPPORT_MCP_URL": "http://order-mcp:8102/mcp"}


def test_probe_command_for_a_tool_call_is_base64_json() -> None:
    cmd = d.probe_command(TOOL)
    assert cmd[:6] == ["python", "-m", "support_target.client.mcp_probe", "track_shipping", "demo-ada", "--args-b64"]
    assert json.loads(base64.b64decode(cmd[6])) == {"customer_key": "demo-ada", "order_id": 1001}


def test_network_aliases_are_validated() -> None:
    args = d.hardened_run_args(name="n", image="i", network="net", env={}, limits=d.SandboxLimits(), labels={},
                               aliases=("order-api",))
    assert args[args.index("--network-alias") + 1] == "order-api"
    with pytest.raises(ValueError):
        d.hardened_run_args(name="n", image="i", network="net", env={}, limits=d.SandboxLimits(), labels={},
                            aliases=("order-api;x",))


async def test_repro_runs_the_mcp_server_from_the_checked_out_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                     no_sleep: None) -> None:  # noqa: F811
    fake = McpDocker()
    monkeypatch.setattr(d, "_run", fake)
    result = await executor(tmp_path).execute(job("repro.run", {"manifest": MANIFEST}), ctx(tmp_path))
    assert result.status == "succeeded", result.error
    assert [(r.route, r.exception_type) for r in result.runs] == [("mcp:track_shipping", "connection_refused")] * 2

    api = next(c for c in fake.named("run", "gt-api-"))
    assert api[api.index("--network-alias") + 1] == "order-api"   # the configured name resolves in the sandbox
    mcp = next(c for c in fake.named("run", "gt-mcp-"))
    name = mcp[mcp.index("--name") + 1]
    for hardening in ("--read-only", "--cap-drop", "--security-opt", "--pids-limit", "--memory"):
        assert hardening in mcp
    env = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in mcp[1:] if "=" in a and a.startswith("SUPPORT_")}
    assert env["SUPPORT_ORDER_API_URL"] == "http://order-api:8199"            # the configuration under test
    assert env["SUPPORT_MCP_URL"] == f"http://{name}:8102/mcp"                # its own name (Host check)
    assert "NOT_SUPPORT" not in env and "SUPPORT_lower" not in env
    assert mcp[-3:] == d.MCP_COMMAND
    probes = [c for c in fake.calls if "support_target.client.mcp_probe" in c]
    assert len(probes) == 2 and all(f"SUPPORT_TEST_MCP_URL=http://{name}:8102/mcp" in p for p in probes)
    # Torn down: MCP server, API, database and network.
    assert fake.named("rm", "gt-mcp-") and fake.named("rm", "gt-api-") and fake.named("rm", "gt-db-")
    assert fake.index(lambda c: c[1:2] == ["rm"] and "gt-mcp-" in c[-1]) < fake.index(
        lambda c: c[1:2] == ["rm"] and "gt-api-" in c[-1])


async def test_an_mcp_server_that_never_listens_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             no_sleep: None) -> None:  # noqa: F811
    fake = McpDocker(mcp_ready=False)
    monkeypatch.setattr(d, "_run", fake)
    result = await executor(tmp_path).execute(job("repro.run", {"manifest": MANIFEST}), ctx(tmp_path))
    assert result.status == "failed" and result.error and result.error["code"] == "mcp_not_ready"
    assert not any("support_target.client.mcp_probe" in c for c in fake.calls)
    assert fake.named("rm", "gt-mcp-") and fake.named("rm", "gt-db-")


async def test_http_replays_start_no_mcp_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                no_sleep: None) -> None:  # noqa: F811
    from tests.unit.test_docker_executor_stack import MANIFEST as HTTP_MANIFEST

    fake = McpDocker()
    monkeypatch.setattr(d, "_run", fake)
    result = await executor(tmp_path).execute(job("repro.run", {"manifest": HTTP_MANIFEST}), ctx(tmp_path))
    assert result.status == "succeeded"
    assert not any(c[1:2] == ["run"] and c[c.index("--name") + 1].startswith("gt-mcp-") for c in fake.calls)
    assert "--network-alias" not in next(c for c in fake.named("run", "gt-api-"))


async def test_verify_gives_the_tests_the_checked_out_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             no_sleep: None) -> None:  # noqa: F811
    fake = McpDocker()
    monkeypatch.setattr(d, "_run", fake)
    monkeypatch.setattr(d, "validate_mount_source", lambda host, roots: Path(host))  # mount policy has its own tests
    params = {"manifest": MANIFEST, "baseline_sha": SHA, "patch_digest": "sha256:" + "f" * 64, "diff": "--- a\n+++ b\n",
              "tests": {"failure_test": "faults/GT-F002/failure_test.py",
                        "verification_test": "faults/GT-F002/verification_test.py",
                        "regression_suite": ["regression/test_order_api_regression.py"]}}
    result = await executor(tmp_path).execute(job("verify.run", params), ctx(tmp_path))
    assert result.status == "succeeded", result.error
    tests = [c for c in fake.calls if len(c) > 1 and c[1] == "run" and "pytest" in " ".join(c)]
    with_config = [c for c in tests if "SUPPORT_LAB_ENV_FILE=/checks/deploy/lab.env" in c]
    assert len(with_config) == 2   # failure test (before) and verification test (after); not the regression suite
    for c in with_config:
        mount = next(a for a in c if a.startswith("type=bind") and "dst=/checks/deploy" in a)
        assert "/deploy," in mount and mount.endswith("readonly")
    servers = [c for c in fake.calls if c[1:2] == ["run"] and c[c.index("--name") + 1].startswith("gt-mcp-")]
    assert len(servers) == 2   # one MCP server per stack (before, after)


async def test_lab_acceptance_replays_the_tool_call_against_the_live_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                         no_sleep: None) -> None:  # noqa: F811
    for ok in (True, False):
        fake = McpDocker(mcp_ok=ok)
        monkeypatch.setattr(d, "_run", fake)
        monkeypatch.setattr(d, "validate_mount_source", lambda host, roots: Path(host))
        src = tmp_path / f"deployed-{ok}"
        (src / "deploy").mkdir(parents=True)
        (src / "deploy" / "lab.env").write_text(LAB_ENV, encoding="utf-8")
        spec = {"tests": {"verification_test": "faults/GT-F002/verification_test.py",
                          "regression_suite": ["regression/test_order_api_regression.py"]},
                "manifest": MANIFEST, "replay_runs": 3}
        stage = await executor(tmp_path)._lab_business(ctx(tmp_path / f"c{ok}"), spec, src, "lab-net", "svc-token-0123456789")
        probes = [c for c in fake.calls if "support_target.client.mcp_probe" in c]
        assert len(probes) == 3 and all(f"SUPPORT_TEST_MCP_URL={d.LAB_ORDER_MCP_URL}" in p for p in probes)
        assert stage.ok is ok, stage.error
        if not ok:
            assert "3/3 replays of the tool call mcp:track_shipping still fail" in (stage.error or "")
