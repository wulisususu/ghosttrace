# Requirements — Final delivery (v1.0.0)

> Written in a Claude Code session on 2026-11-26, from the owner's final-delivery instructions of the same day.
> Scope is packaging what is already done. There is no new feature work, no change to real experiment results or test
> data, and RL-05 / RL-12 stay NOT_RUN.

## Requirement 1 — Evidence

1.1 The three final smokes on the release version (`336aff8`, `3bf1f5a` after the 2026-11-26 rewrite) are in the repository, byte-identical to the lab-host
    originals: GT-F004 `final-1`, GT-F001 `ai-final-1` and GT-F002 `mcp-final-1`. Each file is listed in
    `docs/evidence/final-smokes-2026-11-26/SHA256SUMS`.
1.2 Every checksum file in `docs/evidence/` verifies.

## Requirement 2 — Documents agree with the evidence

2.1 These documents state the same results as `docs/plan/remote-lab-pending.md`: `README.md`, `README.zh-CN.md`,
    `docs/limitations.md` and the RL sync line of `.kiro/specs/ghosttrace/tasks.md`. That is RL-01–04, 06–11 and 13–15
    PASS, RL-05 and RL-12 NOT_RUN, and the final smokes 3/3 PASS.
2.2 Test counts in the documents match the CI run of the tagged commit.

## Requirement 3 — Honest tool record

3.1 `docs/kiro-usage.md` records each AI tool used, by date, as it was actually used. Work done in Claude Code sessions
    is recorded as Claude Code, never as Kiro.

## Requirement 4 — Submission materials

4.1 `docs/submission/devpost.md` is complete English text. Every capability it claims points to code, a test or
    evidence in the repository.
4.2 `docs/submission/release-notes-v1.0.0.md` is ready for the GitHub Release.
4.3 `docs/submission/judges.md` covers judge access: the console URL, the read-only role, what to look at, and where
    the credentials are given (the Devpost private field only). It also covers running and accepting the project
    locally.
4.4 `docs/submission/video-script.md` stays a draft. The video is deferred.

## Requirement 5 — Publication safety

5.1 Before the repository is made public, checks cover the license and notices, secrets in the whole history, and
    personal data in files.
5.2 The agent does not rewrite or force-push history (owner decision 2026-11-26). The owner force-pushed `main` on
    2026-11-26 with every commit under `Kiro IDE <kiro-ide@ghosttrace.invalid>`; trees and messages are unchanged and
    old ids are mapped in `docs/evidence/commit-id-map-2026-11-26.md`. Documents keep the ids that were current when
    they were written.

## Requirement 6 — Owner-gated release steps

6.1 The agent may push the final archive branch and run remote CI.
6.2 Each of the following needs the owner's explicit confirmation in the conversation, every time:
    - merging into `main`;
    - creating the `v1.0.0` tag;
    - creating the GitHub Release;
    - making the repository public.
