# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Runtime configuration for GhostTrace.

Every value comes from environment variables (or an explicit ``Settings``
instance in tests).  Dangerous combinations are rejected at start-up
(PRD §17.1): production defaults to ``LAB_ENABLED=false`` and refuses
missing secrets.

The block marked "LayerTrace-compatible" keeps the exact field names and
defaults of LayerTrace's ``apps/control_plane/config.py`` so the vendored
diagnosis/incident services read identical thresholds through the
``ghosttrace._vendor.layertrace.apps.control_plane.config`` shim.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, cast

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

ROLE_VIEWER = "viewer"
ROLE_OPERATOR = "operator"
ROLE_APPROVER = "approver"
ROLE_ADMIN = "admin"
ROLE_INGEST = "ingest"
ALL_ROLES = (ROLE_VIEWER, ROLE_OPERATOR, ROLE_APPROVER, ROLE_ADMIN, ROLE_INGEST)


_ACTOR_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$")

ReasoningDialect = Literal["none", "deepseek_thinking"]
RcaReasoning = Literal["provider_default", "disabled", "low"]


@dataclass(frozen=True)
class TokenGrant:
    """One configured API credential: actor id, roles and the secret."""

    actor_id: str
    roles: frozenset[str]
    secret: str


@dataclass(frozen=True)
class ModelProfile:
    """One OpenAI-compatible model endpoint usable by an ``LLMProvider``."""

    name: str
    base_url: str
    model: str
    api_key: str
    purposes: frozenset[str]
    input_cost_per_1k: float = 0.0
    output_cost_per_1k: float = 0.0
    # Opt-in reasoning control for purpose="rca" only (llm-rca-empty-output-fix). Off by default;
    # enable only after the endpoint was shown to accept the parameter (spec task 5.2).
    reasoning_dialect: ReasoningDialect = "none"
    rca_reasoning: RcaReasoning = "provider_default"


ReasoningDialectValues = ("none", "deepseek_thinking")
RcaReasoningValues = ("provider_default", "disabled", "low")


def _choice(value: object, allowed: tuple[str, ...], key: str) -> str:
    text = str(value)
    if text not in allowed:
        raise ValueError(f"MODEL_PROFILES_JSON: {key} must be one of {', '.join(allowed)}")
    return text


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    # --- GhostTrace core -------------------------------------------------
    ghosttrace_env: Literal["development", "test", "production"] = "development"
    ghosttrace_base_url: str = "http://127.0.0.1:8080"
    database_url: str = "sqlite+aiosqlite:///./var/ghosttrace.db"
    ghosttrace_session_secret: SecretStr | None = None
    # "actor:role|role:secret,actor2:role:secret2"
    ghosttrace_tokens: SecretStr | None = None
    ghosttrace_cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    ghosttrace_max_body_bytes: int = Field(default=8 * 1024 * 1024, gt=0)
    ghosttrace_max_page_size: int = Field(default=200, gt=0, le=1000)
    ghosttrace_idempotency_ttl_seconds: int = Field(default=24 * 3600, gt=0)
    ghosttrace_rate_limit_per_minute: int = Field(default=600, gt=0)
    ghosttrace_artifact_root: Path = REPO_ROOT / "var" / "artifacts"
    ghosttrace_worktree_root: Path = REPO_ROOT / "var" / "worktrees"
    ghosttrace_rules_dirs: str = ""  # extra rule directories (os.pathsep separated)
    ghosttrace_policy_file: Path = REPO_ROOT / "policies" / "tools.yaml"
    ghosttrace_stale_after_seconds: int = Field(default=120, gt=0)
    ghosttrace_disconnected_after_seconds: int = Field(default=600, gt=0)
    ghosttrace_default_project: str = "prj_demo"

    # --- Lab ------------------------------------------------------------
    lab_enabled: bool = False
    lab_max_ttl_seconds: int = Field(default=180, gt=0, le=3600)
    # ADR-0005: code faults stay live until the patch is applied to the lab.
    lab_code_fault_max_ttl_seconds: int = Field(default=1800, gt=0, le=7200)
    lab_repo_path: Path = REPO_ROOT / "var" / "lab" / "target-repo"
    lab_target_source: Path = REPO_ROOT / "examples" / "customer-support-agent"

    # --- Model (BYOK, OpenAI compatible) --------------------------------
    model_provider: Literal["openai_compatible", "none"] = "openai_compatible"
    model_name: str = ""
    model_base_url: str = ""
    model_api_key: SecretStr | None = None
    model_timeout_seconds: float = Field(default=60.0, gt=0)
    model_max_retries: int = Field(default=2, ge=0, le=5)
    model_max_context_chars: int = Field(default=24_000, gt=1000)
    model_job_token_budget: int = Field(default=60_000, gt=0)
    model_daily_cost_budget_usd: float = Field(default=5.0, ge=0)
    # Hard caps that hold even when a profile has no unit price (cost_per_1k = 0), rolling 24 h.
    model_daily_token_budget: int = Field(default=400_000, gt=0)
    model_daily_request_budget: int = Field(default=200, gt=0)
    model_send_external: bool = True
    # Reasoning control for the default profile's RCA calls; default off (see ModelProfile).
    model_reasoning_dialect: ReasoningDialect = "none"
    model_rca_reasoning: RcaReasoning = "provider_default"
    # JSON list of extra model profiles (see ModelProfile)
    model_profiles_json: str = ""

    # --- AI Aegis --------------------------------------------------------
    aegis_enabled: bool = True
    aegis_mode: Literal["in_process", "sidecar"] = "in_process"
    aegis_base_url: str = "http://127.0.0.1:8741"
    aegis_timeout_seconds: float = Field(default=2.0, gt=0)

    # --- LayerTrace adapter ---------------------------------------------
    layertrace_enabled: bool = False
    layertrace_base_url: str = ""
    layertrace_token: SecretStr | None = None
    layertrace_timeout_seconds: float = Field(default=5.0, gt=0)
    layertrace_page_size: int = Field(default=50, ge=1, le=200)  # LayerTrace caps limit at 200
    layertrace_max_pages: int = Field(default=10, ge=1, le=100)

    # --- Remote Lab Runner ------------------------------------------------
    runner_registration_secret: SecretStr | None = None
    runner_credential_ttl_seconds: int = Field(default=7 * 24 * 3600, gt=0)
    runner_lease_seconds: int = Field(default=60, ge=5, le=3600)
    runner_offline_after_seconds: int = Field(default=90, gt=0)
    runner_max_artifact_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    # ADR-0015: real (docker) runners are always admin-provisioned with a pinned node key. This
    # only lets a *simulated* runner register itself with the secret (development / demos).
    runner_allow_simulated_self_registration: bool = False
    runner_enroll_nonce_ttl_seconds: int = Field(default=120, ge=10, le=900)

    # --- Lab-host container probe (vendored LayerTrace vm_probe) -----------
    # "telemetry": OTLP / event batches register their own service instances (no probe; dev default).
    # "probe": the lab-host probe is the identity authority, as in LayerTrace; telemetry only
    # references instances and stays unresolved until the probe inventory names them.
    ghosttrace_identity_authority: Literal["telemetry", "probe"] = "telemetry"
    probe_registration_secret: SecretStr | None = None
    probe_token_ttl_seconds: int = Field(default=600, gt=0)  # LayerTrace name and default

    # --- Worker ----------------------------------------------------------
    worker_lease_seconds: int = Field(default=120, ge=5)
    worker_poll_seconds: float = Field(default=1.0, gt=0)
    job_max_attempts: int = Field(default=3, ge=1, le=10)

    # --- LayerTrace-compatible thresholds (same names/defaults) ----------
    tenant_id: str = "00000000-0000-0000-0000-000000000001"
    project_id: str = "00000000-0000-0000-0000-000000000001"
    prometheus_url: str = ""
    # LayerTrace retention policy (same names and defaults as upstream apps/control_plane/config.py).
    retention_metrics_days: int = Field(default=7, gt=0)
    retention_span_days: int = Field(default=3, gt=0)
    retention_event_days: int = Field(default=30, gt=0)
    retention_diagnosis_days: int = Field(default=30, gt=0)
    retention_sweep_seconds: int = Field(default=3600, gt=0)
    incident_recovery_stable_seconds: int = 60
    baseline_window_seconds: int = 900
    baseline_min_samples: int = 30
    agent_timeout_multiplier: int = 3
    diagnosis_window_before_seconds: int = 120
    diagnosis_window_after_seconds: int = 30
    topology_max_depth: int = 8
    topology_max_nodes: int = 5000
    clock_skew_degrade_seconds: float = 5.0

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, value: str) -> str:
        if value.startswith("postgresql://") or value.startswith("postgres://"):
            return "postgresql+asyncpg://" + value.split("://", 1)[1]
        if value.startswith("postgresql+psycopg://"):
            return "postgresql+asyncpg://" + value.split("://", 1)[1]
        return value

    @model_validator(mode="after")
    def _reject_dangerous_combinations(self) -> Settings:
        self.token_grants()  # fail at startup on malformed/ambiguous credentials, in every environment
        if self.ghosttrace_env == "production":
            secret = self.ghosttrace_session_secret
            if secret is None or len(secret.get_secret_value()) < 32:
                raise ValueError("production requires GHOSTTRACE_SESSION_SECRET (>= 32 chars)")
            if not self.token_grants():
                raise ValueError("production requires GHOSTTRACE_TOKENS")
            if self.database_url.startswith("sqlite"):
                raise ValueError("production requires PostgreSQL")
        return self

    # ------------------------------------------------------------------
    def token_grants(self) -> list[TokenGrant]:
        """Parse ``GHOSTTRACE_TOKENS`` (``actor:role|role:secret,...``).

        Each actor id and each secret must be unique: sessions are bound to one credential and
        re-resolved per request, so an ambiguous actor id could otherwise map a low-privilege
        login onto another credential's roles.
        """

        raw = self.ghosttrace_tokens.get_secret_value() if self.ghosttrace_tokens else ""
        grants: list[TokenGrant] = []
        actors: set[str] = set()
        secrets_seen: set[str] = set()
        for index, item in enumerate(filter(None, (part.strip() for part in raw.split(","))), start=1):
            parts = item.split(":", 2)
            if len(parts) != 3:
                raise ValueError(f"GHOSTTRACE_TOKENS entry #{index} must be actor:roles:secret")
            actor, roles, secret = parts
            if not _ACTOR_ID.fullmatch(actor):
                raise ValueError(f"GHOSTTRACE_TOKENS entry #{index}: invalid actor id")
            if actor in actors:
                raise ValueError(f"GHOSTTRACE_TOKENS: duplicate actor id {actor!r}; give each credential its own actor id")
            role_set = frozenset(r for r in roles.split("|") if r)
            if not role_set:
                raise ValueError(f"GHOSTTRACE_TOKENS entry #{index}: at least one role is required")
            unknown = role_set - set(ALL_ROLES)
            if unknown:
                raise ValueError(f"unknown roles in GHOSTTRACE_TOKENS: {sorted(unknown)}")
            if len(secret) < 16:
                raise ValueError("each GHOSTTRACE_TOKENS secret must be >= 16 characters")
            if secret in secrets_seen:
                raise ValueError(f"GHOSTTRACE_TOKENS entry #{index}: secret reused by another actor")
            actors.add(actor)
            secrets_seen.add(secret)
            grants.append(TokenGrant(actor_id=actor, roles=role_set, secret=secret))
        return grants

    def session_secret(self) -> bytes:
        if self.ghosttrace_session_secret is not None:
            return self.ghosttrace_session_secret.get_secret_value().encode()
        # Development only: derive from tokens so restarts keep sessions valid.
        grants = self.token_grants()
        return ("dev-session:" + "".join(g.secret for g in grants)).encode()

    def model_profiles(self) -> list[ModelProfile]:
        profiles: list[ModelProfile] = []
        if self.model_provider != "none" and self.model_name and self.model_base_url:
            profiles.append(
                ModelProfile(
                    name="default",
                    base_url=self.model_base_url,
                    model=self.model_name,
                    api_key=self.model_api_key.get_secret_value() if self.model_api_key else "",
                    purposes=frozenset({"rca", "patch", "agent"}),
                    reasoning_dialect=self.model_reasoning_dialect,
                    rca_reasoning=self.model_rca_reasoning,
                )
            )
        if self.model_profiles_json.strip():
            for item in json.loads(self.model_profiles_json):
                profiles.append(
                    ModelProfile(
                        name=str(item["name"]),
                        base_url=str(item["base_url"]),
                        model=str(item["model"]),
                        api_key=str(item.get("api_key", "")),
                        purposes=frozenset(item.get("purposes", ["rca", "patch"])),
                        input_cost_per_1k=float(item.get("input_cost_per_1k", 0.0)),
                        output_cost_per_1k=float(item.get("output_cost_per_1k", 0.0)),
                        reasoning_dialect=cast(ReasoningDialect, _choice(
                            item.get("reasoning_dialect", "none"), ReasoningDialectValues, "reasoning_dialect")),
                        rca_reasoning=cast(RcaReasoning, _choice(
                            item.get("rca_reasoning", "provider_default"), RcaReasoningValues, "rca_reasoning")),
                    )
                )
        return profiles

    def rules_dirs(self) -> list[Path]:
        import os

        dirs = [REPO_ROOT / "rules"]
        dirs.extend(Path(p) for p in self.ghosttrace_rules_dirs.split(os.pathsep) if p)
        return dirs

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")


_override: Settings | None = None


@lru_cache(maxsize=1)
def _cached() -> Settings:
    return Settings()


def get_settings() -> Settings:
    return _override if _override is not None else _cached()


def set_settings(settings: Settings | None) -> None:
    """Install explicit settings (tests, CLI).  ``None`` restores env loading."""

    global _override
    _override = settings
    _cached.cache_clear()
