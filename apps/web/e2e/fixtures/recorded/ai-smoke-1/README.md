# Recorded responses: GT-F001 `ai-smoke-1` (2026-11-25)

**These are recorded responses, not a live system.** The browser tests use them only to check that the console renders
real, attested evidence correctly ("real run", "verified", approval and lab apply).

| | |
|---|---|
| Source | GhostTrace API on the lab host (`http://127.0.0.1:8080`), deploy `e0605a4` (`26b374f` on `main`, same tree). |
| How | Read-only `GET` requests with the configured viewer-only token (`judge-viewer`). The token was read inside the host script and never printed or stored. |
| When | 2026-11-26 (Kiro IDE session, spec `playwright-console-acceptance`). |
| Records | Incident `6f4b54ce`, patch `5435d55c` v1, verification `bdd1a153` and the approval and lab apply of `ai-smoke-1`. Full evidence is in `docs/evidence/lab-2026-11-25/`. |
| Redaction | Before committing, the bodies were checked for private addresses (`172.31.*`), e-mail addresses and bearer tokens; none were present. Trace IDs, digests and commit IDs are kept because they are the evidence. |

The file names are the API paths with `/` replaced by `__`.
