# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Session ↔ credential binding and GHOSTTRACE_TOKENS validation (privilege-escalation regression).

Reported P1: with ``alice:admin:<A>`` and ``alice:viewer:<B>`` configured, a login with the
viewer token B produced a cookie that was later re-resolved by actor id alone and could pick up
the first ``alice`` grant (admin). Fixed twice over: duplicate actor ids (and reused secrets) are
refused when the configuration loads, and a session is bound to a keyed id of the exact token
that created it, re-checked on every request.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from ghosttrace.api import auth
from ghosttrace.config import Settings, set_settings

pytestmark = [pytest.mark.security]

ADMIN_SECRET = "alice-admin-secret-0123456789"
VIEWER_SECRET = "bob-viewer-secret-0123456789"
SESSION_SECRET = "unit-session-secret-0123456789-abcdefghij"


def make_settings(tokens: str) -> Settings:
    return Settings(ghosttrace_env="test", ghosttrace_tokens=tokens, ghosttrace_session_secret=SESSION_SECRET)


@pytest.fixture
def configure() -> Iterator[object]:
    def _apply(tokens: str) -> Settings:
        value = make_settings(tokens)
        set_settings(value)
        return value

    yield _apply
    set_settings(None)


def _login(token: str) -> str:
    principal = auth.authenticate_token(token)
    assert principal is not None
    return auth.create_session_cookie(principal, csrf_token="csrf-0123456789")


def _resolve(cookie: str) -> auth.Principal | None:
    return auth.verify_session(cookie, csrf_header=None, csrf_cookie=None, write=False)


def _signed(payload: dict[str, object]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"{body}.{auth._sign(body)}"


# ------------------------------------------------------------------ configuration validation
def test_duplicate_actor_ids_are_refused_at_load() -> None:
    with pytest.raises(ValidationError, match="duplicate actor id 'alice'"):
        make_settings(f"alice:admin:{ADMIN_SECRET},alice:viewer:{VIEWER_SECRET}")


def test_reused_secret_across_actors_is_refused() -> None:
    with pytest.raises(ValidationError, match="secret reused"):
        make_settings(f"alice:admin:{ADMIN_SECRET},bob:viewer:{ADMIN_SECRET}")


@pytest.mark.parametrize("tokens, message", [
    ("alice-admin-no-secret", "actor:roles:secret"),
    (f":viewer:{VIEWER_SECRET}", "invalid actor id"),
    (f"al ice:viewer:{VIEWER_SECRET}", "invalid actor id"),
    (f"alice::{VIEWER_SECRET}", "at least one role"),
    ("alice:viewer:short", ">= 16 characters"),
    (f"alice:root:{VIEWER_SECRET}", "unknown roles"),
])
def test_malformed_entries_are_refused_at_load(tokens: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        make_settings(tokens)


def test_validation_runs_in_every_environment_not_only_production() -> None:
    with pytest.raises(ValidationError):
        Settings(ghosttrace_env="development", ghosttrace_tokens=f"a:viewer:{VIEWER_SECRET},a:admin:{ADMIN_SECRET}")


# ------------------------------------------------------------------ session binding
def test_session_resolves_to_the_logged_in_credential_only(configure) -> None:  # type: ignore[no-untyped-def]
    configure(f"alice:viewer|operator|approver|admin:{ADMIN_SECRET},bob:viewer:{VIEWER_SECRET}")
    viewer = _resolve(_login(VIEWER_SECRET))
    admin = _resolve(_login(ADMIN_SECRET))
    assert viewer is not None and viewer.actor_id == "bob" and viewer.roles == frozenset({"viewer"})
    assert admin is not None and admin.actor_id == "alice" and "admin" in admin.roles
    assert viewer.credential_id != admin.credential_id


def test_session_of_a_rotated_token_dies_even_if_the_actor_id_remains(configure) -> None:  # type: ignore[no-untyped-def]
    """The P1 scenario re-expressed: same actor id, different (admin) credential → no access."""

    configure(f"alice:viewer:{VIEWER_SECRET}")
    cookie = _login(VIEWER_SECRET)
    configure(f"alice:viewer|admin:{ADMIN_SECRET}")
    assert _resolve(cookie) is None


def test_removed_token_loses_access_and_role_changes_apply(configure) -> None:  # type: ignore[no-untyped-def]
    configure(f"alice:viewer|operator:{VIEWER_SECRET},bob:admin:{ADMIN_SECRET}")
    cookie = _login(VIEWER_SECRET)
    configure(f"alice:viewer:{VIEWER_SECRET},bob:admin:{ADMIN_SECRET}")   # operator revoked
    principal = _resolve(cookie)
    assert principal is not None and principal.roles == frozenset({"viewer"})
    configure(f"bob:admin:{ADMIN_SECRET}")                                 # token removed
    assert _resolve(cookie) is None


def test_cookie_roles_and_actor_are_not_trusted(configure) -> None:  # type: ignore[no-untyped-def]
    configure(f"alice:admin:{ADMIN_SECRET},bob:viewer:{VIEWER_SECRET}")
    bob = auth.authenticate_token(VIEWER_SECRET)
    assert bob is not None
    expires = int(time.time()) + 600
    # Even a correctly signed payload claiming admin roles keeps bob's configured roles.
    escalated = _resolve(_signed({"actor": "bob", "cred": bob.credential_id, "roles": ["admin"], "csrf": "c",
                                  "expires": expires}))
    assert escalated is not None and escalated.roles == frozenset({"viewer"})
    # bob's credential id paired with alice's actor id resolves to nothing.
    assert _resolve(_signed({"actor": "alice", "cred": bob.credential_id, "roles": ["admin"], "csrf": "c",
                             "expires": expires})) is None


def test_legacy_actor_only_cookies_are_rejected(configure) -> None:  # type: ignore[no-untyped-def]
    configure(f"alice:admin:{ADMIN_SECRET}")
    legacy = _signed({"actor": "alice", "roles": ["admin"], "csrf": "c", "expires": int(time.time()) + 600})
    assert _resolve(legacy) is None


def test_credential_id_is_keyed_not_a_plain_hash(configure) -> None:  # type: ignore[no-untyped-def]
    import hashlib

    configure(f"alice:admin:{ADMIN_SECRET}")
    cred = auth.credential_id(ADMIN_SECRET)
    assert cred != hashlib.sha256(ADMIN_SECRET.encode()).hexdigest() and ADMIN_SECRET not in cred
    set_settings(Settings(ghosttrace_env="test", ghosttrace_tokens=f"alice:admin:{ADMIN_SECRET}",
                          ghosttrace_session_secret="another-session-secret-0123456789-xyz"))
    assert auth.credential_id(ADMIN_SECRET) != cred


def test_sessions_need_a_user_credential(configure) -> None:  # type: ignore[no-untyped-def]
    configure(f"alice:admin:{ADMIN_SECRET}")
    with pytest.raises(ValueError, match="user API token"):
        auth.create_session_cookie(auth.Principal(actor_id="alice", roles=frozenset({"admin"}), kind="user"),
                                   csrf_token="c")
    with pytest.raises(ValueError, match="user API token"):
        auth.create_session_cookie(auth.Principal(actor_id="r1", roles=frozenset(), kind="runner", credential_id="x"),
                                   csrf_token="c")
