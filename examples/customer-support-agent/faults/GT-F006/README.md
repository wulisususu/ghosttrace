# GT-F006 — agent tool-call loop (P1; the brief's "GT-F003 loop")

Requires a real model that loops (e.g. a tool returning an error the model keeps
retrying). Detection (R13) uses AI Aegis behaviour similarity on the trace's
tool spans and is covered by in-process tests with a scripted model; a live
lab demonstration is NOT_RUN until a model endpoint is configured.
