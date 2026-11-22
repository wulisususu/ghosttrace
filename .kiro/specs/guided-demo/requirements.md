# Requirements Document — Guided Demo (P1)

> Written in a Claude Code session on 2026-11-22 **before** the implementation,
> for the owner's P1 item: a guided workflow on the existing React console that
> reuses the existing APIs and pages, shows real / simulated / verified / failed
> at every step, and gives a first-time user one main line through the product.
> `tasks.md` is updated as tasks are done.

## Introduction

The console has a page per object (incidents, reproductions, patches,
verifications, approvals, Fault Lab), and the incident page has a workflow bar.
A first-time user does not know the order in which these pages tell one story
("a fault is injected, detected, diagnosed, reproduced, patched, verified,
approved by a human, applied, and the business recovers"), nor which results
were real executions.

The Guided Demo is one page that walks one incident through that story. It is
**read-only**: it derives every step from the existing API, links to the page
where the step's action already lives, and never runs, approves or simulates
anything itself.

## Requirements

### Requirement 1 — One main line

1. The console SHALL have a "Guide" page (`/guide`, `/guide/:incidentId`)
   reachable from the main navigation and from the overview.
2. The page SHALL show the eight steps of the main flow in order: inject fault,
   detect, diagnose, reproduce, propose patch, verify, human approval, apply and
   business recovery.
3. The page SHALL mark the first step that is not finished as the **next step**
   and say what to do and where (a link to the existing page, deep-linked to the
   right tab or object).
4. With no incident yet, the page SHALL point to the Fault Lab and explain that
   the guide follows the first incident that appears.
5. The user SHALL be able to pick another incident; the default is the newest
   open incident.

### Requirement 2 — Honest state at every step

1. Every step SHALL show one state from a fixed vocabulary: `not started`,
   `in progress`, `waiting for a human`, `real`, `simulated`, `verified`,
   `done`, `needs attention`, `failed`. States SHALL be told apart by a word and a
   shape, never by colour alone (the console's existing badge rules).
2. A step backed by a runner execution (inject, reproduce, verify, apply) SHALL
   show `real` only when the API reports `execution_mode = real`, and
   `simulated` whenever it reports `simulated`.
3. The verify step SHALL show `verified` only when the verification run has
   `verified = true` (real, attested, before-fail / after-pass / regression
   passed). A `PASSED` simulated run SHALL show `simulated`, never `verified`.
4. The apply step SHALL show `real` only for `business_recovered`; `rolled_back`,
   `aborted` and `needs_attention` SHALL show `failed` / `needs attention`;
   `simulated` SHALL show `simulated`.
5. A diagnosis SHALL show who produced it (rules only, rules plus a validated
   LLM hypothesis, LLM where the rules found nothing) and its assessment;
   `insufficient_evidence` / `contradicted` SHALL show `needs attention` /
   `failed`.
6. The approval step SHALL show `waiting for a human` until a human approval
   exists; the page SHALL offer no approve action of its own.
7. The fault-injection step is linked to the incident only by target and time
   (the newest experiment on the same target created before the incident was
   first seen); the page SHALL say so.
8. Every step SHALL show the identifiers it was derived from (short IDs) and
   link to them.

### Requirement 3 — Reuse, no new backend

1. The page SHALL use only existing `GET` endpoints; no backend change is needed.
2. The incident detail page SHALL accept `?tab=` so the guide can deep-link to a
   tab (timeline, evidence, diagnosis, reproductions, patches).
3. All strings SHALL exist in English and Chinese (`zh.ts` has the same keys).

### Requirement 4 — Tests

1. The state derivation SHALL be a pure function with unit tests for every
   state of every step, including the dishonest cases (simulated `PASSED`,
   real but not verified, rolled back after deploy).
2. A page test SHALL render the guide from mocked API responses and check the
   next step and the badges.
