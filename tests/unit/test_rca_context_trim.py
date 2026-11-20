# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Whole-section context trimming and untrusted delimiters (llm-rca-empty-output-fix task 3.5)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from ghosttrace.rca.context import (
    SYSTEM_PROMPT,
    UNTRUSTED_CLOSE,
    UNTRUSTED_OPEN,
    _untrusted,
    assemble_sections,
)

HEADER = ["INCIDENT x: title (category from rules: c, severity high)", "WINDOW a .. b"]


def eid(n: int) -> str:
    return f"{n:036d}"


def cand(n: int, reasons: str = "") -> str:
    return f'{{"rule_id": "R{n}", "reasons": ["{reasons}"]}}'


def evidence(n: int, message: str = "") -> list[str]:
    group = [f'{{"evidence_id": "{eid(n)}", "kind": "exception.recorded", "claim": "c"}}']
    if message:
        group.append(_untrusted(f"exception_message:{n}", message))
    return group


def balanced(text: str) -> bool:
    depth = 0
    for line in text.splitlines():
        if line.startswith(UNTRUSTED_OPEN):
            depth += 1
            if depth > 1:
                return False
        if line == UNTRUSTED_CLOSE:
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and text.count(UNTRUSTED_OPEN) == text.count(UNTRUSTED_CLOSE)


def test_under_limit_is_unchanged_join() -> None:
    groups = [evidence(1, "boom"), evidence(2)]
    snippet = ["SOURCE f.py (authorized, lines around 3):", _untrusted("source:f.py", "    3| x = 1")]
    text, truncated, kept = assemble_sections(HEADER, [cand(10)], groups, snippet, limit=24_000)
    expected = "\n".join([*HEADER, "RULE CANDIDATES (deterministic):", cand(10),
                          "EVIDENCE (cite these ids only):", *groups[0], *groups[1], *snippet])
    assert text == expected and truncated is False and kept is True


def test_drops_whole_sections_in_order() -> None:
    groups = [evidence(i, "m" * 900) for i in range(8)]
    cands = [cand(i, "r" * 400) for i in range(4)]
    snippet = ["SOURCE f.py (authorized, lines around 3):", _untrusted("source:f.py", "s" * 2000)]
    text, truncated, kept = assemble_sections(HEADER, cands, groups, snippet, limit=6000)
    assert truncated and len(text) <= 6000 and balanced(text)
    assert '"rule_id": "R0"' in text and eid(0) in text  # the most important items stay
    assert '"rule_id": "R3"' not in text and eid(7) not in text


@settings(max_examples=150, deadline=None)
@given(messages=st.lists(st.text(max_size=1200), min_size=1, max_size=9),
       n_cands=st.integers(min_value=0, max_value=4), snippet_len=st.integers(min_value=0, max_value=3000),
       limit=st.integers(min_value=8_000, max_value=30_000))
def test_trim_keeps_blocks_whole(messages: list[str], n_cands: int, snippet_len: int, limit: int) -> None:
    groups = [evidence(i, m) for i, m in enumerate(messages)]
    snippet = ["SOURCE f.py (authorized, lines around 3):", _untrusted("source:f.py", "s" * snippet_len)] if snippet_len else []
    cands = [cand(i) for i in range(n_cands)]
    text, truncated, kept = assemble_sections(HEADER, cands, groups, snippet, limit=limit)
    assert balanced(text) and len(text) <= limit
    assert text.startswith(HEADER[0]) and eid(0) in text
    assert kept == (bool(snippet) and "SOURCE f.py" in text)
    full = "\n".join([*HEADER, "RULE CANDIDATES (deterministic):", *cands, "EVIDENCE (cite these ids only):",
                      *[line for g in groups for line in g], *snippet])
    assert truncated == (text != full)


PIECES = st.lists(st.sampled_from(["UNTRUSTED_DATA", ">>>", "<<<", "x", "\n", " "]), max_size=12).map("".join)


@settings(max_examples=200, deadline=None)
@given(text=PIECES)
def test_untrusted_block_never_closes_early(text: str) -> None:
    block = _untrusted("exception_message:x", text)
    assert block.count(UNTRUSTED_CLOSE) == 1 and block.endswith(UNTRUSTED_CLOSE)
    assert block.count(UNTRUSTED_OPEN) == 1 and block.startswith(UNTRUSTED_OPEN)


def test_prompt_is_generic_and_bounded() -> None:
    assert "At most 3 hypotheses" in SYSTEM_PROMPT and "nothing else" in SYSTEM_PROMPT
    for fault_specific in ("shipping_status", "tracking_status", "repository.py", "build_order_view", "GT-F"):
        assert fault_specific not in SYSTEM_PROMPT
