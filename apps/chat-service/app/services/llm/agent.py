from __future__ import annotations

import json
from typing import Any

import litellm
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import tool as lc_tool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.prebuilt import create_react_agent

from app.config import Settings
from app.services.tools.web_search import WebSearchError, format_results_for_model
from app.services.tools.web_search import web_search as _do_web_search


class _LiteLLMChat(BaseChatModel):
    litellm_model: str
    request_timeout: float = 60.0
    max_tokens: int | None = None

    @property
    def _llm_type(self) -> str:
        return "litellm"

    @staticmethod
    def _to_litellm(messages: list[BaseMessage]) -> list[dict]:
        out = []
        for m in messages:
            if isinstance(m, SystemMessage):
                out.append({"role": "system", "content": m.content or ""})
            elif isinstance(m, HumanMessage):
                out.append({"role": "user", "content": m.content or ""})
            elif isinstance(m, AIMessage):
                entry: dict[str, Any] = {"role": "assistant", "content": m.content or ""}
                if m.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc["args"]),
                            },
                        }
                        for tc in m.tool_calls
                    ]
                out.append(entry)
            elif isinstance(m, ToolMessage):
                out.append({
                    "role": "tool",
                    "content": m.content or "",
                    "tool_call_id": m.tool_call_id,
                })
        return out

    @staticmethod
    def _to_ai_message(resp: Any) -> AIMessage:
        msg = resp.choices[0].message
        content = msg.content or ""
        usage = getattr(resp, "usage", None)
        metadata: dict[str, int] = {}
        if usage:
            metadata = {
                "input_tokens": getattr(usage, "prompt_tokens", 0),
                "output_tokens": getattr(usage, "completion_tokens", 0),
                "total_tokens": getattr(usage, "total_tokens", 0),
            }
        tool_calls = []
        for tc in getattr(msg, "tool_calls", None) or []:
            tool_calls.append({
                "id": tc.id,
                "name": tc.function.name,
                "args": json.loads(tc.function.arguments or "{}"),
                "type": "tool_call",
            })
        return AIMessage(content=content, tool_calls=tool_calls, usage_metadata=metadata)

    def bind_tools(self, tools, **kwargs):
        formatted = [convert_to_openai_tool(t) for t in tools]
        return self.bind(tools=formatted, **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        resp = litellm.completion(
            model=self.litellm_model,
            messages=self._to_litellm(messages),
            stop=stop,
            timeout=self.request_timeout,
            max_tokens=self.max_tokens,
            **kwargs,
        )
        return ChatResult(generations=[ChatGeneration(message=self._to_ai_message(resp))])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        resp = await litellm.acompletion(
            model=self.litellm_model,
            messages=self._to_litellm(messages),
            stop=stop,
            timeout=self.request_timeout,
            max_tokens=self.max_tokens,
            **kwargs,
        )
        return ChatResult(generations=[ChatGeneration(message=self._to_ai_message(resp))])

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        resp = await litellm.acompletion(
            model=self.litellm_model,
            messages=self._to_litellm(messages),
            stop=stop,
            timeout=self.request_timeout,
            max_tokens=self.max_tokens,
            stream=True,
            stream_options={"include_usage": True},
            **kwargs,
        )
        usage = None
        async for chunk in resp:
            usage = getattr(chunk, "usage", None) or usage
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            tool_call_chunks = [
                {"name": tc.function.name, "args": tc.function.arguments, "id": tc.id, "index": tc.index}
                for tc in getattr(delta, "tool_calls", None) or []
            ]
            if delta.content or tool_call_chunks:
                yield ChatGenerationChunk(message=AIMessageChunk(
                    content=delta.content or "",
                    tool_call_chunks=tool_call_chunks,
                ))
        if usage:
            yield ChatGenerationChunk(message=AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": usage.prompt_tokens,
                    "output_tokens": usage.completion_tokens,
                    "total_tokens": usage.total_tokens,
                },
            ))


def _make_tools(settings: Settings) -> list:
    @lc_tool
    async def web_search(query: str) -> str:
        """Search the web for current, real-time information — news, prices, scores, schedules, recent events."""
        try:
            results = await _do_web_search(
                query,
                base_url=settings.searxng_url,
                max_results=settings.web_search_max_results,
            )
            return format_results_for_model(results)
        except WebSearchError as exc:
            return f"Search failed: {exc}"

    return [web_search]


def build_agent(*, model: str, settings: Settings):
    llm = _LiteLLMChat(
        litellm_model=model, request_timeout=settings.llm_timeout_s, max_tokens=settings.max_reply_tokens
    )
    return create_react_agent(llm, _make_tools(settings))


def dicts_to_lc(messages: list[dict[str, Any]]) -> list[BaseMessage]:
    result: list[BaseMessage] = []
    for m in messages:
        role = m["role"]
        content = m.get("content") or ""
        if role == "system":
            result.append(SystemMessage(content=content))
        elif role == "user":
            result.append(HumanMessage(content=content))
        elif role == "assistant":
            raw_tool_calls = m.get("tool_calls")
            if raw_tool_calls:
                lc_calls = [
                    {
                        "id": tc["id"],
                        "name": tc["function"]["name"],
                        "args": json.loads(tc["function"].get("arguments") or "{}"),
                        "type": "tool_call",
                    }
                    for tc in raw_tool_calls
                ]
                result.append(AIMessage(content=content, tool_calls=lc_calls))
            else:
                result.append(AIMessage(content=content))
        elif role == "tool":
            result.append(ToolMessage(content=content, tool_call_id=m.get("tool_call_id", "")))
    return result
