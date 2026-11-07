# GT-F001 — Order API code exception (primary demo)

- **Purpose:** a real Python `KeyError` in the Order API (`HTTP 500`) on order lookup.
- **Injection:** `inject.py` commits `fault.patch` to the *authorized lab repository*
  (never GhostTrace's tree) and asks the runner to rebuild/restart the
  `ghosttrace.lab=true` order-api container from that commit.
- **Real impact:** `GET /orders/{id}` fails for every customer; the agent's
  `get_order` tool fails; customer tasks fail.
- **Restore:** `restore.py` commits the baseline tree back (history kept) and
  restarts the container; idempotent. TTL is up to `LAB_CODE_FAULT_MAX_TTL_SECONDS`
  (ADR-0005) so a verified patch can be applied while the fault is live.
- **Oracle:** `expected.yaml` is used only by independent acceptance tests and
  is excluded from the lab repository; diagnosis and patch generation never see it.
- **Tests:** `baseline_test.py` (healthy), `failure_test.py` (fault present),
  `verification_test.py` (fixed and no unintended side effects).
