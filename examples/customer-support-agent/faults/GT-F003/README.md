# GT-F003 — controlled HTTP 503

Adapted from LayerTrace's `real_lab.py` tool-503 mode: the runner writes an
expiring fault file into the labelled order-api container; the Order API's
`LabFaultMiddleware` answers 503 on business routes until the file expires or
is removed. GhostTrace must classify transient vs persistent and must not treat
it as a code bug.
