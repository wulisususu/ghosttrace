# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Chat model factory (OpenAI-compatible, BYOK). ``None`` means model_unavailable."""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from support_target.config import TargetSettings


def build_chat_model(settings: TargetSettings) -> BaseChatModel | None:
    if not (settings.model_name and settings.model_base_url):
        return None
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=settings.model_name,
        base_url=settings.model_base_url,
        api_key=settings.model_api_key.get_secret_value() if settings.model_api_key else "unused",  # type: ignore[arg-type]
        temperature=settings.model_temperature,
        timeout=settings.model_timeout_seconds,
        max_retries=1,
    )
