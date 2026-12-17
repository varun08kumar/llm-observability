"""LiteLLM-backed inference client, now powered by a LangGraph ReAct agent.

The agent (see langgraph_agent.py) handles multi-step tool calling through a
proper state machine instead of the previous single-round-trip approach. Both
the non-streaming and streaming paths delegate to it.

Observability:
  - complete(): wrapped by observation_context in chat_service.py.
  - stream():   the observe_stream context here captures accumulated text,
                token counts and finish reason for the SDK event.
"""

from __future__ import annotations

from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage
from llm_obs_sdk import observe_stream
from llm_obs_shared.logging import get_logger

from app.config import Settings
from app.services.langgraph_agent import build_agent, dicts_to_lc
from app.services.providers import provider_for_model

logger = get_logger(__name__)

# Keep drop_params global so ChatLiteLLM / LiteLLM silently drops unsupported
# parameters rather than raising on providers that don't accept them.
import litellm

litellm.drop_params = True
litellm.suppress_debug_info = True


class LLMError(Exception):
    """Raised when an inference call fails after provider-level handling."""


class LLMClient:
    """Thin orchestration layer over the LangGraph ReAct agent."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def complete(self, *, model: str, messages: list[dict[str, Any]]) -> tuple[str, dict]:
        """Non-streaming completion. Returns (text, usage).

        The LangGraph agent may call web_search one or more times before
        producing its final answer — unlike the previous implementation which
        was capped at a single tool round trip.
        """
        agent = build_agent(model=model, settings=self._settings)
        try:
            result = await agent.ainvoke({"messages": dicts_to_lc(messages)})
        except Exception as exc:
            raise LLMError(str(exc)) from exc

        final: AIMessage = result["messages"][-1]

        # Sum usage_metadata across every AIMessage in the graph run so the
        # caller gets aggregate token counts for multi-step tool calls.
        usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        for msg in result["messages"]:
            if isinstance(msg, AIMessage):
                meta = getattr(msg, "usage_metadata", None) or {}
                usage["prompt_tokens"] += meta.get("input_tokens", 0)
                usage["completion_tokens"] += meta.get("output_tokens", 0)
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]

        return final.content or "", usage

    async def stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream a completion, yielding semantic events.

        Yields dicts of shape ``{"type": "token"|"tool_call"|"usage"}``.
        The observe_stream SDK event is emitted automatically when the stream
        finishes (or errors).

        Events emitted:
          token      — {"type": "token", "content": str}
          tool_call  — {"type": "tool_call", "name": str, "query": str}
          usage      — {"type": "usage", "prompt_tokens": int,
                        "completion_tokens": int, "total_tokens": int}
        """
        agent = build_agent(model=model, settings=self._settings)
        provider = provider_for_model(model)

        async with observe_stream(
            provider=provider, model=model, messages=messages, endpoint="/chat/stream"
        ) as span:
            try:
                prompt_tokens = completion_tokens = 0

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
