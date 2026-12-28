from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import litellm
from langchain_core.messages import AIMessage

from app.config import Settings
from app.services.llm.agent import build_agent, dicts_to_lc
from app.services.llm.providers import provider_for_model
from llm_obs_sdk import observe_stream
from llm_obs_shared.logging import get_logger

logger = get_logger(__name__)

litellm.drop_params = True
litellm.suppress_debug_info = True


class LLMError(Exception):
    pass


class LLMClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def complete(self, *, model: str, messages: list[dict[str, Any]]) -> tuple[str, dict]:
        provider = provider_for_model(model)

        async with observe_stream(
            provider=provider, model=model, messages=messages, endpoint="/chat"
        ) as span:
            try:
                agent = build_agent(model=model, settings=self._settings)
                result = await agent.ainvoke({"messages": dicts_to_lc(messages)})
            except Exception as exc:
                raise LLMError(str(exc)) from exc

            final: AIMessage = result["messages"][-1]
            usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            for msg in result["messages"]:
                if isinstance(msg, AIMessage):
                    meta = getattr(msg, "usage_metadata", None) or {}
                    usage["prompt_tokens"] += meta.get("input_tokens", 0)
                    usage["completion_tokens"] += meta.get("output_tokens", 0)
            usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]

            content = final.content or ""
            span.add_text(content)
            span.set_usage(
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
            )
            span.set_metadata(finish_reason="stop")

        return content, usage

    async def summarize(self, *, model: str, messages: list[dict[str, Any]]) -> str:
        """A plain completion with no tools, used to compact old history."""

        async with observe_stream(
            provider=provider_for_model(model), model=model, messages=messages, endpoint="/chat/compaction"
        ) as span:
            try:
                response = await litellm.acompletion(
                    model=model,
                    messages=messages,
                    timeout=self._settings.llm_timeout_s,
                    max_tokens=self._settings.max_reply_tokens,
                )
                text = (response.choices[0].message.content or "").strip()
                if not text:
                    raise ValueError("The model returned an empty summary.")
            except Exception as exc:
                raise LLMError(str(exc)) from exc
            usage = response.usage
            span.add_text(text)
            span.set_usage(prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens)
        return text

    async def stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
    ) -> AsyncIterator[dict[str, Any]]:
        provider = provider_for_model(model)

        async with observe_stream(
            provider=provider, model=model, messages=messages, endpoint="/chat/stream"
        ) as span:
            try:
                prompt_tokens = completion_tokens = 0
                # Inside the span, so a failure to build the agent is logged too.
                agent = build_agent(model=model, settings=self._settings)

                async for event in agent.astream_events(
                    {"messages": dicts_to_lc(messages)}, version="v2"
                ):
                    kind = event["event"]

                    if kind == "on_chat_model_stream":
                        content = event["data"]["chunk"].content
                        if content:
                            span.add_text(content)
                            yield {"type": "token", "content": content}

                    elif kind == "on_tool_start":
                        tool_input = event["data"].get("input") or {}
                        query = tool_input.get("query", "")
                        yield {"type": "tool_call", "name": "web_search", "query": query}

                    elif kind == "on_chat_model_end":
                        output = event["data"].get("output")
                        meta = getattr(output, "usage_metadata", None) or {}
                        prompt_tokens += meta.get("input_tokens", 0)
                        completion_tokens += meta.get("output_tokens", 0)

                span.set_usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
                span.set_metadata(finish_reason="stop")
                yield {
                    "type": "usage",
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                }
            except Exception as exc:
                logger.warning("Streaming completion failed", extra={"model": model, "error": str(exc)})
                raise LLMError(str(exc)) from exc
