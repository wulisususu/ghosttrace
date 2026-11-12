# Lab-host evidence, 2026-11-12 (EC2, deployed `cdc74d4`, lab target `f609d6c`)

One JSON file per run, written by `scripts/lab/driver.py` on the host; every run is listed, none dropped.`rehearsal-*` runs stopped at `awaiting_approval` and were restored; their patches were then rejected so they cannot be approved. `ttl-gt-f003-1` waited for the TTL watchdog instead of a manual restore.

| kind | run | result | mode | attested | diagnosis | apply | restore | restore verified | error |
|---|---|---|---|---|---|---|---|---|---|
| gt-f002 | 1 | PASS | real | True | dependency.connection_refused |  | restored | True |  |
| gt-f002 | 2 | PASS | real | True | dependency.connection_refused |  | restored | True |  |
| gt-f002 | 3 | PASS | real | True | dependency.connection_refused |  | restored | True |  |
| gt-f003 | 1 | PASS | real | True | dependency.unavailable |  | restored | True |  |
| gt-f003 | 2 | PASS | real | True | dependency.unavailable |  | restored | True |  |
| gt-f003 | 3 | PASS | real | True | dependency.unavailable |  | restored | True |  |
| rehearsal-ai | 1 | REHEARSAL_OK | real | True | application.code_exception |  | restored | True |  |
| rehearsal-drill | 1 | REHEARSAL_OK | real | True | application.code_exception |  | restored | True |  |
| ttl-gt-f003 | 1 | PASS | real | True |  |  | restored | True |  |
