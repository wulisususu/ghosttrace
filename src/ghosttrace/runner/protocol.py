# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Remote lab runner protocol (ADR-0007, M11).

Only these job kinds exist. Every parameter is validated by a Pydantic model
with ``extra="forbid"``; there is no free-form command, shell string,
arbitrary git URL or Docker passthrough anywhere in the protocol. Runners
report ``execution_mode`` explicitly; ``simulated`` results can never become
verified facts.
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
    input: HttpRequestSpec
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


class LabApplyPatchParams(_Strict):
    patch_id: str
    approval_id: str
    patch_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    diff: str = Field(min_length=10, max_length=200_000)
    baseline_sha: str
    applied_commit: str
    service: Literal["order-api", "order-mcp", "support-agent"]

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
    error: dict[str, Any] | None = None


def validate_params(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    model = PARAMS_MODELS.get(kind)
    if model is None:
        raise ValueError(f"unknown runner job kind {kind!r}")
    return model.model_validate(params).model_dump(mode="json")
