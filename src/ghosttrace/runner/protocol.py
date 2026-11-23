# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Remote lab runner protocol (ADR-0007, M11).

Only these job kinds exist. Every parameter is validated by a Pydantic model
with ``extra="forbid"``; there is no free-form command, shell string,
arbitrary git URL or Docker passthrough anywhere in the protocol. Runners
report ``execution_mode`` explicitly; ``simulated`` results can never become
verified facts, and ``real`` results count only with a verified signed
manifest from a provisioned runner (ADR-0015, ``runner/attestation.py``).
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PROTOCOL_VERSION = "1.0"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SAFE_PATH_RE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9_./\-]{1,300}$")
SERVICE_NAMES = ("order-api", "order-mcp", "support-agent")
JobKind = Literal["lab.inject_fault", "lab.restore_fault", "lab.health_check", "lab.apply_patch", "repro.run", "verify.run"]
JOB_KINDS: tuple[str, ...] = ("lab.inject_fault", "lab.restore_fault", "lab.health_check", "lab.apply_patch",
                              "repro.run", "verify.run")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


MAX_REPLAY_BODY_BYTES = 16_384


class HttpRequestSpec(_Strict):
    """A replayable business request (no bodies with secrets; identity is a seed reference).

    ``json_body`` is replayed verbatim. A POST must carry its body: ingestion never records
    request bodies (L11 redaction), so a POST whose body is unknown cannot be replayed
    faithfully and is refused when the manifest is built.
    """

    service: Literal["order-api"] = "order-api"
    method: Literal["GET", "POST"]
    path: str = Field(pattern=r"^/[A-Za-z0-9_\-/]{1,200}$")
    identity_ref: str = Field(pattern=r"^seed:[a-z0-9\-]{1,64}$", description="fictional seeded identity key")
    json_body: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _body_matches_method(self) -> HttpRequestSpec:
        if self.method == "GET" and self.json_body is not None:
            raise ValueError("GET replays carry no body")
        if self.method == "POST" and self.json_body is None:
            raise ValueError("POST replays need the exact JSON body")
        if self.json_body is not None and len(json.dumps(self.json_body, separators=(",", ":")).encode()) > MAX_REPLAY_BODY_BYTES:
            raise ValueError(f"replay body exceeds {MAX_REPLAY_BODY_BYTES} bytes")
        return self


MAX_TOOL_ARGUMENT_BYTES = 4096
MAX_RECOVERY_TOOLS = 5  # spec mcp-recovery-evidence: tool replays per lab acceptance
MAX_RUNS_PER_TOOL = 3
RECOVERY_REPLAY_BUDGET_SECONDS = 300  # all extra tool replays of one acceptance


class McpToolCallSpec(_Strict):
    """A replayable MCP tool call (spec ``mcp-config-repair``, requirement 2).

    Arguments come only from the trusted fault catalogue (telemetry redacts tool arguments); the
    customer identity is a seed reference. The probe calls the tool through the MCP protocol.
    """

    kind: Literal["mcp_tool"] = "mcp_tool"
    service: Literal["order-mcp"] = "order-mcp"
    tool: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    arguments: dict[str, Any] = Field(default_factory=dict)
    identity_ref: str = Field(pattern=r"^seed:[a-z0-9\-]{1,64}$", description="fictional seeded identity key")

    @field_validator("arguments")
    @classmethod
    def _small_flat_arguments(cls, value: dict[str, Any]) -> dict[str, Any]:
        for key, item in value.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", key):
                raise ValueError(f"tool argument name {key!r} is not allowed")
            if not isinstance(item, (str, int, float, bool)) or isinstance(item, str) and len(item) > 500:
                raise ValueError(f"tool argument {key!r} must be a short scalar")
        if len(json.dumps(value, separators=(",", ":")).encode()) > MAX_TOOL_ARGUMENT_BYTES:
            raise ValueError(f"tool arguments exceed {MAX_TOOL_ARGUMENT_BYTES} bytes")
        return value

    @property
    def route(self) -> str:
        return f"mcp:{self.tool}"


ReplayInput = HttpRequestSpec | McpToolCallSpec


class FailureSignature(_Strict):
    exception_type: str | None = Field(default=None, max_length=128)
    http_status: int | None = Field(default=None, ge=100, le=599)
    route: str | None = Field(default=None, max_length=200)
    top_frame_function: str | None = Field(default=None, max_length=200)
    top_frame_file: str | None = Field(default=None, max_length=300)


class ReproductionManifest(_Strict):
    schema_version: Literal["1.0"] = "1.0"
    target_id: str
    lab_repo: Literal["authorized-lab-repo"] = "authorized-lab-repo"
    source_commit: str
    lock_digest: str | None = None
    image_digest: str | None = None  # resolved by the runner when it builds the image
    mode: Literal["live_execution", "recorded_response_replay", "synthetic_fixture"] = "live_execution"
    input: ReplayInput
    fault_condition: dict[str, Any] = Field(default_factory=dict)
    data_seed: Literal["support-lab-v1"] = "support-lab-v1"
    environment: dict[str, str] = Field(default_factory=dict)
    runs: int = Field(default=3, ge=1, le=10)
    timeout_seconds: int = Field(default=120, ge=10, le=900)
    expected_failure: FailureSignature
    steps: list[str] = Field(default_factory=list)

    @field_validator("source_commit")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not SHA_RE.fullmatch(value):
            raise ValueError("source_commit must be a full 40-hex git SHA of the lab repository")
        return value

    @field_validator("environment")
    @classmethod
    def _no_secrets(cls, value: dict[str, str]) -> dict[str, str]:
        for key in value:
            if any(s in key.upper() for s in ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")):
                raise ValueError(f"environment may not carry secrets ({key})")
        return value


class ReproRunParams(_Strict):
    reproduction_id: str
    manifest: ReproductionManifest


class TestSelection(_Strict):
    __test__ = False  # not a pytest class

    failure_test: str = Field(min_length=1, max_length=300)
    verification_test: str = Field(min_length=1, max_length=300)
    regression_suite: list[str] = Field(min_length=1, max_length=50)

    @field_validator("failure_test", "verification_test")
    @classmethod
    def _path(cls, value: str) -> str:
        if not SAFE_PATH_RE.fullmatch(value):
            raise ValueError(f"unsafe test path {value}")
        return value

    @field_validator("regression_suite")
    @classmethod
    def _paths(cls, value: list[str]) -> list[str]:
        for item in value:
            if not SAFE_PATH_RE.fullmatch(item):
                raise ValueError(f"unsafe test path {item}")
        return value


class VerifyRunParams(_Strict):
    verification_id: str
    patch_id: str
    patch_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    diff: str = Field(min_length=10, max_length=200_000)
    baseline_sha: str
    manifest: ReproductionManifest
    tests: TestSelection
    resource_limits: dict[str, str] = Field(default_factory=lambda: {"cpus": "1", "memory": "768m", "pids": "256"})

    @field_validator("baseline_sha")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not SHA_RE.fullmatch(value):
            raise ValueError("baseline_sha must be a full git SHA")
        return value


class LabInjectParams(_Strict):
    experiment_id: str
    scenario_id: str = Field(pattern=r"^GT-F\d{3}$")
    target_label: Literal["ghosttrace.lab=true"] = "ghosttrace.lab=true"
    service: Literal["order-api", "order-mcp", "support-agent"]
    ttl_seconds: int = Field(ge=1, le=7200)
    kind: Literal["code_patch", "config_patch", "fault_file", "prompt_injection", "agent_behavior"]
    lab_commit: str | None = None  # code/config faults: commit of the authorized lab repo to run
    fault_file: dict[str, Any] | None = None
    note: dict[str, Any] | None = None


class LabRestoreParams(_Strict):
    experiment_id: str
    scenario_id: str = Field(pattern=r"^GT-F\d{3}$")
    service: Literal["order-api", "order-mcp", "support-agent"]
    kind: Literal["code_patch", "config_patch", "fault_file", "prompt_injection", "agent_behavior"]
    lab_commit: str | None = None  # commit restoring the baseline tree
    baseline_state: dict[str, Any] = Field(default_factory=dict)


class LabHealthParams(_Strict):
    services: list[Literal["order-api", "order-mcp", "support-agent"]] = Field(min_length=1)


class UnprovenTool(_Strict):
    tool: str = Field(max_length=64)
    service: str = Field(max_length=128)
    reason: str = Field(max_length=300)


class RecoveryCalls(_Strict):
    """Every failed tool operation of the incident (spec ``mcp-recovery-evidence``): the read-only,
    idempotent ones the runner replays, and the rest, which stay unproven until real traffic."""

    calls: list[McpToolCallSpec] = Field(default_factory=list, max_length=MAX_RECOVERY_TOOLS)
    unproven: list[UnprovenTool] = Field(default_factory=list, max_length=50)
    failed_on: dict[str, list[str]] = Field(default_factory=dict)


class LabAcceptanceSpec(_Strict):
    """What the runner must prove after deploying a patch to the lab (ADR-0014, P1-04).

    ``tests`` and ``manifest`` are the selection and the failing request of the verification
    the approval was based on, so the live lab is held to the same business bar.
    """

    health_timeout_seconds: int = Field(default=120, ge=10, le=900)
    stability_seconds: int = Field(default=10, ge=0, le=300)  # services without a Docker healthcheck
    tests: TestSelection
    manifest: ReproductionManifest | None = None
    replay_runs: int = Field(default=3, ge=1, le=10)
    recovery: RecoveryCalls = Field(default_factory=RecoveryCalls)


class LabApplyPatchParams(_Strict):
    patch_id: str
    approval_id: str
    patch_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    diff: str = Field(min_length=10, max_length=200_000)
    baseline_sha: str
    applied_commit: str
    service: Literal["order-api", "order-mcp", "support-agent"]
    acceptance: LabAcceptanceSpec

    @field_validator("baseline_sha", "applied_commit")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not SHA_RE.fullmatch(value):
            raise ValueError("baseline_sha must be a full git SHA")
        return value


PARAMS_MODELS: dict[str, type[_Strict]] = {
    "repro.run": ReproRunParams,
    "verify.run": VerifyRunParams,
    "lab.inject_fault": LabInjectParams,
    "lab.restore_fault": LabRestoreParams,
    "lab.health_check": LabHealthParams,
    "lab.apply_patch": LabApplyPatchParams,
}
REQUIRED_CAPABILITY = {kind: kind for kind in JOB_KINDS}


class RunOutcome(_Strict):
    run_index: int = Field(ge=0)
    exit_code: int | None = None
    route: str | None = Field(default=None, max_length=200)  # path the replay actually requested
    http_status: int | None = None
    exception_type: str | None = None
    top_frame_function: str | None = None
    top_frame_file: str | None = None
    duration_ms: int = Field(ge=0)
    output_digest: str | None = None
    log_excerpt: str = Field(default="", max_length=4000)


class TestRunReport(_Strict):
    __test__ = False  # not a pytest class

    command_template: Literal["pytest"] = "pytest"
    selection: list[str]
    exit_code: int
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    errors: int = Field(ge=0)
    skipped: int = Field(ge=0)
    duration_ms: int = Field(ge=0)
    log_excerpt: str = Field(default="", max_length=8000)


class EnvironmentReport(_Strict):
    source_commit: str
    image_digest: str  # image the (patched) build ran in
    baseline_image_digest: str | None = None  # verify.run: image of the unpatched baseline track
    lock_digest: str | None = None
    resource_limits: dict[str, str] = Field(default_factory=dict)
    network: Literal["none", "internal"] = "internal"
    runner_version: str


AcceptanceStage = Literal["deployed", "health_verified", "business_recovered"]
ACCEPTANCE_STAGES: tuple[AcceptanceStage, ...] = ("deployed", "health_verified", "business_recovered")


class StageReport(_Strict):
    stage: AcceptanceStage
    ok: bool
    duration_ms: int = Field(default=0, ge=0)
    detail: dict[str, Any] = Field(default_factory=dict)
    tests: list[TestRunReport] = Field(default_factory=list)
    runs: list[RunOutcome] = Field(default_factory=list)
    evidence_sha256: list[str] = Field(default_factory=list, max_length=20)  # artifacts uploaded for this stage
    error: str | None = Field(default=None, max_length=2000)


class RecoveryReport(_Strict):
    """Automatic redeploy of the approved baseline after a failed acceptance stage."""

    attempted: bool
    ok: bool
    commit: str | None = None
    stages: list[StageReport] = Field(default_factory=list)
    error: str | None = Field(default=None, max_length=2000)


class LabAcceptanceReport(_Strict):
    service: str
    commit: str
    stages: list[StageReport] = Field(default_factory=list, max_length=3)
    recovery: RecoveryReport | None = None

    def failed_stage(self) -> str | None:
        """First stage that did not pass, including stages that never ran."""

        passed = [s.stage for s in self.stages if s.ok]
        for index, stage in enumerate(ACCEPTANCE_STAGES):
            if index >= len(passed) or passed[index] != stage:
                return stage
        return None


class RunnerResult(_Strict):
    protocol_version: Literal["1.0"] = "1.0"
    execution_mode: Literal["real", "simulated"]
    status: Literal["succeeded", "failed"]
    environment: EnvironmentReport | None = None
    runs: list[RunOutcome] = Field(default_factory=list)
    before: TestRunReport | None = None
    after: TestRunReport | None = None
    regression: TestRunReport | None = None
    side_effects: dict[str, Any] = Field(default_factory=dict)
    lab: dict[str, Any] = Field(default_factory=dict)
    acceptance: LabAcceptanceReport | None = None  # lab.apply_patch (ADR-0014)
    error: dict[str, Any] | None = None


def validate_params(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    model = PARAMS_MODELS.get(kind)
    if model is None:
        raise ValueError(f"unknown runner job kind {kind!r}")
    return model.model_validate(params).model_dump(mode="json")
