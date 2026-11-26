# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: LayerTrace@2c50073 packages/contracts/schemas.py (vendored response models
#   TaskRunPage, IncidentPage, IncidentDetail, DiagnosisOut, EvidenceOut, StatusResponse)
#   to validate every payload from a live LayerTrace control plane.
"""Read-only adapter for a running LayerTrace deployment (PRD §5.1, optional P1).

The adapter is ``connected`` only after a real call succeeds; failures are
recorded with their class (permission_denied / unavailable / contract_violation).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import ValidationError

from ghosttrace._vendor.layertrace.packages.contracts.schemas import (
    DiagnosisOut,
    EvidenceOut,
    IncidentDetail,
    IncidentPage,
    StatusResponse,
    TaskRunPage,
)

_LAST_PROBE: dict[str, Any] | None = None


def last_probe() -> dict[str, Any] | None:
    return _LAST_PROBE


class LayerTraceError(RuntimeError):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.stage: str | None = None  # set by the importer: status / incidents / tasks / diagnoses


class LayerTraceClient:
    def __init__(self, base_url: str, token: str, *, timeout: float = 5.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not base_url:
            raise ValueError("LayerTrace base URL is not configured")
        if httpx.URL(base_url).userinfo:
            # The base URL is stored as the source identity and shown in the console; never embed credentials.
            raise ValueError("LayerTrace base URL must not embed credentials; use LAYERTRACE_TOKEN")
        self.base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._timeout = timeout
        self._transport = transport

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        global _LAST_PROBE
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=self._timeout, headers=self._headers,
                                         transport=self._transport) as client:
                response = await client.get(path, params=params)
        except httpx.TimeoutException as exc:
            self._record(False, "unavailable", f"timeout calling {path}", started)
            raise LayerTraceError("unavailable", "LayerTrace timed out") from exc
        except httpx.HTTPError as exc:
            self._record(False, "unavailable", type(exc).__name__, started)
            raise LayerTraceError("unavailable", "LayerTrace unreachable") from exc
        if response.status_code in (401, 403):
            self._record(False, "permission_denied", f"HTTP {response.status_code}", started)
            raise LayerTraceError("permission_denied", "LayerTrace rejected the credentials")
        if response.status_code >= 400:
            self._record(False, "degraded", f"HTTP {response.status_code}", started)
            raise LayerTraceError("degraded", f"LayerTrace returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:  # json.JSONDecodeError is a ValueError
            self._record(False, "contract_violation", f"non-JSON response from {path}", started)
            raise LayerTraceError("contract_violation", "LayerTrace returned a non-JSON response") from exc
        self._record(True, "healthy", None, started)
        return payload

    def _record(self, ok: bool, state: str, error: str | None, started: float) -> None:
        global _LAST_PROBE
        _LAST_PROBE = {"ok": ok, "state": state, "error": error, "base_url": self.base_url,
                       "latency_ms": int((time.perf_counter() - started) * 1000),
                       "at": datetime.now(UTC).isoformat()}

    @staticmethod
    def _validate(model: Any, data: Any) -> Any:
        global _LAST_PROBE
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            # Field paths and error types only: upstream values never reach the probe or the UI.
            problems = [{"loc": ".".join(str(p) for p in e["loc"]), "type": e["type"]}
                        for e in exc.errors(include_input=False, include_url=False, include_context=False)[:10]]
            if _LAST_PROBE is not None:
                _LAST_PROBE = {**_LAST_PROBE, "ok": False, "state": "contract_violation",
                               "error": f"{model.__name__}: {problems}"[:300]}
            raise LayerTraceError("contract_violation", "LayerTrace payload violates its published contract") from exc

    async def status(self) -> StatusResponse:
        return self._validate(StatusResponse, await self._get("/api/v1/status"))

    async def tasks(self, *, limit: int = 50, cursor: str | None = None) -> TaskRunPage:
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        return self._validate(TaskRunPage, await self._get("/api/v1/tasks", params))

    async def incidents(self, *, limit: int = 50, cursor: str | None = None) -> IncidentPage:
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        return self._validate(IncidentPage, await self._get("/api/v1/incidents", params))

    async def incident(self, incident_id: str) -> IncidentDetail:
        return self._validate(IncidentDetail, await self._get(f"/api/v1/incidents/{incident_id}"))

    async def diagnoses(self, incident_id: str) -> list[DiagnosisOut]:
        data = await self._get(f"/api/v1/incidents/{incident_id}/diagnoses")
        if not isinstance(data, list):
            global _LAST_PROBE
            if _LAST_PROBE is not None:
                _LAST_PROBE = {**_LAST_PROBE, "ok": False, "state": "contract_violation",
                               "error": "diagnoses: expected a list"}
            raise LayerTraceError("contract_violation", "LayerTrace diagnoses response is not a list")
        return [self._validate(DiagnosisOut, item) for item in data]

    async def evidence(self, evidence_id: str) -> EvidenceOut:
        return self._validate(EvidenceOut, await self._get(f"/api/v1/evidence/{evidence_id}"))
