"""LLM access through OpenRouter (OpenAI-compatible) via LangChain, with error mapping."""
from __future__ import annotations

import asyncio
from typing import Any

import openai
from langchain_openai import ChatOpenAI

from app.core.config import Settings
from app.core.errors import ConfigurationError, LLMError


def build_llm_factory(settings: Settings):
    def factory() -> Any:
        if not settings.openrouter_api_key:
            raise ConfigurationError(
                "The LLM is not configured. Set OPENROUTER_API_KEY (and optionally LLM_MODEL) in .env.",
                code="llm_not_configured",
            )
        return ChatOpenAI(
            model=settings.llm_model, api_key=settings.openrouter_api_key, base_url=settings.openrouter_base_url,
            temperature=settings.llm_temperature, timeout=settings.llm_timeout_seconds, max_retries=0,
            default_headers={"X-Title": "KnowledgeOps AI"},
        )

    return factory


async def ask_llm(llm: Any, messages: list[Any], timeout: float) -> str:
    try:
        resp = await asyncio.wait_for(llm.ainvoke(messages), timeout=timeout)
    except asyncio.TimeoutError as exc:
        raise LLMError("The LLM request timed out.") from exc
    except openai.AuthenticationError as exc:
        raise LLMError("OpenRouter rejected the API key (check OPENROUTER_API_KEY).", code="llm_auth_failed") from exc
    except openai.RateLimitError as exc:
        raise LLMError("The LLM provider rate limit was reached; try again shortly.") from exc
    except openai.APIConnectionError as exc:
        raise LLMError("Could not reach OpenRouter (network error).") from exc
    except openai.APIStatusError as exc:
        raise LLMError(f"The LLM provider returned an error ({exc.status_code}). Check LLM_MODEL.") from exc
    content = resp.content if isinstance(resp.content, str) else "".join(
        p.get("text", "") if isinstance(p, dict) else str(p) for p in resp.content)
    if not content.strip():
        raise LLMError("The LLM returned an empty response.")
    return content
