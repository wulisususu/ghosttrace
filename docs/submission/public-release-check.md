# Pre-publication check (2026-11-26)

Read-only checks run before the repository is made public. Nothing was changed by these checks.

## 1. Secrets: no findings

- **Method.** Every blob reachable from any ref was scanned: 39 refs (local branches and `origin/*`), 3164 blobs, with
  `ai-aegis/` and `LayerTrace/` excluded. The scan ran on the lab host, so no secret value left it. Two checks:
  - **Real secret values.** Every value read from `/opt/ghosttrace/.env`, `deploy/lab-host/.env`,
    `/etc/ghosttrace/model.key` and `/etc/ghosttrace/runner.env` was searched for. That covers the model API keys,
    tokens, the database password, the session secret and the model key. Only key names and paths were printed.
  - **Generic patterns.** Private key blocks, AWS key ids, GitHub tokens, `sk-` keys, Slack tokens, Bearer literals,
    JWTs.
- **Result.** No real secret value occurs in any blob of the history.
  - The only "value" hits were non-secret settings: runner name, lab network name, model provider and model name.
  - The only pattern hits are the fake test keys `sk-live-should-never-reach-the-model` and `sk-abcdef…`. They exist so
    the redaction tests can assert that a key never reaches the model.
- **Tracked files.** No `.env` is tracked; `.gitignore` covers `.env`, `ai-aegis/` and `LayerTrace/`.
- **Lab host address.** The public IP does not occur in the history. The private VPC address (172.x) occurs in 8
  deploy and RL-04 evidence files. It is not routable from the internet.

## 2. Evidence checksums: all match

- `SHA256SUMS` in `final-smokes-2026-11-26/`, `rl04-2026-11-25/d1-rehearsal/` and `rl04-2026-11-26-d2/d2-lab/`: OK.
- Backup checksums: `deploy-2026-11-26/backup.sha256` and `predeploy-2026-11-26/*.sha256` equal the dump files on the
  lab host.
- 75 repository evidence files have a file of the same name in `/var/lib/ghosttrace-evidence/`:
  - **73 identical.**
  - **2 differ, both explained; the repository copies are the originals:**
    - `lab-2026-11-12/rehearsal-ai-1.json`: the host file was overwritten by the 2026-11-22 rehearsal of the same name.
      The 2026-11-22 version is in `lab-2026-11-22/rehearsal-ai-1.json` and is identical to the host file.
    - `lab-2026-11-23/ai-8-strict.json`: the host file was regenerated at 09:52Z with a newer checker output format
      (same verdict, STRICT_PASS). The repository copy is the 08:26Z version that was committed.

**Re-check 2026-11-26 (after the rewrite of `main`):** `scripts/secret_scan.py` 0 findings in 858 tracked files
locally and 0 in CI run 45831668998; no private-key, `sk-…`, `ghp_…` or `AKIA…` value in tracked files; the only
e-mail addresses in files are test or tool addresses (`example.com`, `*.invalid`, `*.test`, `users.noreply.github.com`).
`LICENSE` (Apache-2.0), `NOTICE` (LayerTrace, and AI Aegis with its SecureVector notice chain) and
`THIRD_PARTY_NOTICES.md` are present.

## 3. Personal data in commit metadata

Making the repository public publishes every commit's author and committer name and e-mail, on every branch.

**State on GitHub, checked 2026-11-26 after the owner's force-push of `main` (`3025712` → `e8a1d29`):**

| Ref | Identities | Note |
|---|---|---|
| `main` (189 commits) | `Kiro IDE <kiro-ide@ghosttrace.invalid>` only | trees, dates and messages unchanged; ids mapped in `docs/evidence/commit-id-map-2026-11-26.md`. 64 messages still carry a `Co-Authored-By: Claude Opus 5.5` trailer and 51 a `Co-Authored-By: Kiro IDE` trailer |
| `integration/2026-11-24`, `integration/2026-11-26` | `GhostTrace Developer <…@privaterelay.appleid.com>`, `MoQiwen <…@qq.com>`, `Kiro IDE <kiro@users.noreply.github.com>`, `Kiro IDE <kiro-ide@ghosttrace.invalid>` | not rewritten; they still publish the private-relay and QQ addresses |
| tags | none | |

The secret scan in §1 still holds for the rewritten `main`: every tree and message is identical to the scanned history.

Open for the owner: whether to delete the two `integration/*` branches on GitHub before the repository is public,
and which identity the final-delivery commits on `docs/final-smokes-archive-2026-11-26` should carry. Those commits
were made in a Claude Code session; the agent does not commit under the Kiro IDE identity. Local backup refs, never
pushed: `backup/main-before-rewrite-2026-11-26`, `backup/final-smokes-archive-pre-rewrite-2026-11-26`,
`backup/claude-code-history-2026-11-08`.

## 4. Open before publication

- Kiro usage: `docs/kiro-usage.md` has no entries between 2026-11-13 and 2026-11-24. Work in that period, and on
  2026-11-26 (GT-F002 `final-1` and this archive), was done in Claude Code sessions. The log must not present that work
  as Kiro usage. How to describe it is the owner's decision.
- Judge access: a viewer account for `https://gt.wulisu.top`. Give its credentials only in the Devpost private testing
  field, never in the repository or the video.
