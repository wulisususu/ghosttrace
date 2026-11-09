# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Support target configuration (env prefix ``SUPPORT_``)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class TargetSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SUPPORT_", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./var/support-lab.db"
    order_api_url: str = "http://127.0.0.1:8101"
    mcp_url: str = "http://127.0.0.1:8102/mcp"
    # Extra Host headers the MCP server accepts (comma-separated, ``host:port`` or
    # ``host:*``). The host of ``mcp_url`` and loopback are always allowed.
    mcp_allowed_hosts: str = ""
    agent_url: str = "http://127.0.0.1:8103"
    # Shared secret between MCP server and Order API (service-to-service).
    service_token: SecretStr = SecretStr("dev-service-token-change-me")
    refund_intent_ttl_seconds: int = 600

    # OpenAI-compatible model for the agent (BYOK). Empty → model_unavailable.
    model_name: str = ""
    model_base_url: str = ""
    model_api_key: SecretStr | None = None
    model_timeout_seconds: float = 30.0
    model_temperature: float = 0.0

    # Telemetry towards GhostTrace
    otlp_endpoint: str = ""  # e.g. http://ghosttrace:8080/api/v1/otlp
    ghosttrace_url: str = ""  # task events: {url}/api/v1/events:batch
    ghosttrace_token: SecretStr | None = None
    service_instance_id: str = ""  # defaults to service@container/host
    workload_state_dir: str = "./var/support-workload"
    # Lab instrumentation: dangerous tools write a sentinel file when they execute.
    sentinel_dir: str = "./var/support-sentinels"
    policy_file: str = ""  # defaults to <repo>/policies/tools.yaml

    def otlp_headers(self) -> dict[str, str]:
        """GhostTrace's OTLP endpoint needs the same ingest token as the task-event API."""

        token = self.ghosttrace_token.get_secret_value() if self.ghosttrace_token else ""
        return {"Authorization": f"Bearer {token}"} if token else {}


@lru_cache(maxsize=1)
def get_target_settings() -> TargetSettings:
    return TargetSettings()


def reset_target_settings() -> None:
    get_target_settings.cache_clear()
