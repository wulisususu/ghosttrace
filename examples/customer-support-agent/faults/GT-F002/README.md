# GT-F002 — connection refused (config fault)

The lab copy of `deploy/lab.env` gets a wrong Order API port; the runner
recreates the labelled `order-mcp` container with that file. Tool calls fail
with a real `connection refused`. GhostTrace should cite the observed target
address and propose a one-line config fix in the lab copy only. Restore commits
the baseline tree back and recreates the container.
