# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""LangGraph-backed support agent (``langchain.agents.create_agent``)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver

from support_target.agent.prompts import SYSTEM_PROMPT


def build_support_agent(
    model: BaseChatModel, tools: Sequence[BaseTool], middleware: Sequence[Any]
) -> Any:
    return create_agent(
        model,
        list(tools),
        system_prompt=SYSTEM_PROMPT,
        middleware=list(middleware),
        checkpointer=InMemorySaver(),
        name="support-agent",
    )
