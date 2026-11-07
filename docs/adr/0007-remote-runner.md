# ADR-0007: Remote trusted runner, pull model

- Status: accepted (2026-11-07)

Only `ghosttrace-runner` (on a separate lab host) may talk to Docker. It
registers with a registration secret, receives a scoped credential (hash
stored server-side), and **pulls** jobs over HTTPS (`claim` with lease,
`heartbeat`, `complete`, `fail`, artifact upload). Jobs are typed
(`lab.inject_fault`, `lab.restore_fault`, `repro.run`, `verify.run`,
`lab.apply_patch`, `lab.health_check`) with Pydantic-validated parameters;
there is no shell, no arbitrary git URL, no Docker API pass-through. The API
process never holds Docker credentials and the LLM never reaches the runner.
Until a real lab host exists, `FakeRunnerExecutor` exercises the protocol and
every result it produces is stamped `execution_mode="simulated"`, which can
never yield `verified=true` (DB CHECK constraint).
