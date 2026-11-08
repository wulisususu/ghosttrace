# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""``ghosttrace`` command line: bootstrap, migrations, OpenAPI export, lab repo, health.

Commands that need a real Docker lab say so and exit non-zero instead of
pretending to succeed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

from ghosttrace.config import REPO_ROOT, get_settings


def _bootstrap() -> int:
    """Environment check + reversible init. Never overwrites .env or data."""

    checks = []
    for tool in ("git", "docker", "node", "pnpm"):
        checks.append((tool, shutil.which(tool) is not None))
    env = REPO_ROOT / ".env"
    checks.append((".env present", env.exists()))
    if env.exists() and (env.stat().st_mode & 0o077):
        print("WARNING: .env is readable by group/others; run: chmod 600 .env")
    for name, ok in checks:
        print(f"{'PASS' if ok else 'MISSING':8s} {name}")
    if not env.exists():
        print("Create it from the template: cp .env.example .env && chmod 600 .env (then set secrets)")
    try:
        settings = get_settings()
        print(f"PASS     settings load (env={settings.ghosttrace_env}, lab_enabled={settings.lab_enabled})")
    except Exception as exc:  # pragma: no cover - configuration errors
        print(f"FAIL     settings: {exc}")
        return 1
    return 0


def _migrate() -> int:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(str(REPO_ROOT / "alembic.ini")), "head")
    return 0


def _export_openapi(path: str) -> int:
    from ghosttrace.api.app import create_app

    spec = create_app().openapi()
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(spec.get('paths', {}))} paths)")
    return 0


def _lab_init_repo() -> int:
    from ghosttrace.lab.repository import init_lab_repo

    settings = get_settings()
    repo = init_lab_repo(settings.lab_target_source, settings.lab_repo_path)
    print(f"lab repository {repo.path} at {repo.head()}")
    return 0


async def _health() -> int:
    import httpx

    url = get_settings().ghosttrace_base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=5) as client:
        failed = False
        for path in ("/health/live", "/health/ready"):
            try:
                r = await client.get(url + path)
                print(f"{r.status_code} {path} {r.text[:200]}")
                failed |= r.status_code != 200
            except httpx.HTTPError as exc:
                print(f"FAIL {path} {type(exc).__name__}")
                failed = True
    return 1 if failed else 0


def _needs_lab(name: str) -> int:
    print(f"{name}: requires the dedicated Docker lab host and a registered docker runner. "
          "See docs/plan/remote-lab-pending.md and docs/runbooks/remote-lab.md. NOT_RUN.")
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ghosttrace")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("bootstrap")
    sub.add_parser("migrate")
    exp = sub.add_parser("export-openapi")
    exp.add_argument("path", nargs="?", default="docs/api/openapi.json")
    lab = sub.add_parser("lab")
    lab.add_argument("action", choices=["init-repo", "restore-all"])
    sub.add_parser("health")
    demo = sub.add_parser("demo")
    demo.add_argument("scenario")
    sub.add_parser("verify-demo")
    args = parser.parse_args(argv)
    if args.cmd == "bootstrap":
        return _bootstrap()
    if args.cmd == "migrate":
        return _migrate()
    if args.cmd == "export-openapi":
        return _export_openapi(args.path)
    if args.cmd == "lab" and args.action == "init-repo":
        return _lab_init_repo()
    if args.cmd == "lab":
        return _needs_lab("lab restore-all")
    if args.cmd == "health":
        return asyncio.run(_health())
    if args.cmd == "demo":
        return _needs_lab(f"demo {args.scenario}")
    if args.cmd == "verify-demo":
        return _needs_lab("verify-demo")
    return 1


if __name__ == "__main__":
    sys.exit(main())
