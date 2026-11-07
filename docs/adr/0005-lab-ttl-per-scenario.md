# ADR-0005: Per-scenario lab TTL

- Status: accepted (2026-11-07)

LayerTrace limits lab faults to 180 s. A code fault (GT-F001) must stay live
until the approved patch is applied to the lab and a new business request
proves recovery (PRD §13.3 step 11). Resource/service faults keep the
180 s cap (`LAB_MAX_TTL_SECONDS`); code faults may run up to
`LAB_CODE_FAULT_MAX_TTL_SECONDS` (default 1800 s). Every experiment still has
a deadline and an independent restore path.
