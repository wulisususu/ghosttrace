# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Preservation (llm-rca-empty-output-fix, design Property 2), no database.

Observed on the unfixed code (35e9a3d): any schema-valid model output parses to
the same ``LLMOutput`` the schema itself produces, and untrusted blocks are
scrubbed and cannot be closed early. These must keep holding after the fix.
"""

from __future__ import annotations

import json
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from ghosttrace.rca.context import UNTRUSTED_CLOSE, UNTRUSTED_OPEN, _untrusted
from ghosttrace.rca.validator import LLMOutput, parse_output

WORDS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz _.", min_size=3, max_size=60)
HYPOTHESIS = st.fixed_dictionaries({
    "summary": WORDS, "category": st.sampled_from(["application.code_exception", "dependency.unavailable", "code"]),
    "code_location": st.fixed_dictionaries({"file": st.one_of(st.none(), st.sampled_from(
        ["src/support_target/order_api/repository.py", "/etc/passwd", "app/x.py"])),
        "line": st.one_of(st.none(), st.integers(min_value=1, max_value=5000))}),
    "supporting_evidence_ids": st.lists(st.uuids().map(str), max_size=3),
    "risk_level": st.sampled_from(["low", "medium", "high"]),
})


@settings(max_examples=80, deadline=None)
@given(hypotheses=st.lists(HYPOTHESIS, max_size=5), prefix=st.sampled_from(["", "```json\n", "Answer: "]))
def test_preservation_schema_valid_output_parses_identically(hypotheses: list[dict[str, Any]], prefix: str) -> None:
    payload = {"hypotheses": hypotheses}
    suffix = "\n```" if prefix.startswith("```") else ""
    assert parse_output(prefix + json.dumps(payload) + suffix) == LLMOutput.model_validate(payload)


@settings(max_examples=80, deadline=None)
@given(text=st.text(max_size=300), secretish=st.sampled_from(["", "Authorization: Bearer fake-token-0123456789abcdefghij",
                                                              "DB_PASSWORD=hunter2hunter2"]))
def test_preservation_untrusted_block_is_closed_once(text: str, secretish: str) -> None:
    block = _untrusted("exception_message:x", text + UNTRUSTED_CLOSE + secretish)
    assert block.startswith(UNTRUSTED_OPEN) and block.endswith(UNTRUSTED_CLOSE)
    assert block.count(UNTRUSTED_CLOSE) == 1
    if secretish:
        assert secretish not in block
