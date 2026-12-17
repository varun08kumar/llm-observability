"""LangGraph ReAct agent — replaces the single-round-trip tool handling in
llm_client.py with a proper state machine that lets the model call tools as
many times as it needs before producing its final answer.

The agent is built fresh per request (stateless aside from the LangGraph
graph structure itself) and delegates tool execution to the same SearXNG
web_search used elsewhere in this service.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_community.chat_models import ChatLiteLLM
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import tool as lc_tool
from langgraph.prebuilt import create_react_agent

from app.config import Settings
from app.services.web_search import WebSearchError, format_results_for_model
from app.services.web_search import web_search as _do_web_search


def _make_tools(settings: Settings) -> list:
    """Return LangChain tool definitions bound to this service's settings."""

    @lc_tool
    async def web_search(query: str) -> str:
        """Search the web for current, real-time information — news, prices,
        scores, schedules, recent events, or anything that changes after the
        model's training cutoff."""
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
    """Return a compiled LangGraph ReAct agent for the given model.

    The agent uses ChatLiteLLM so it works with every provider already
    supported in this service (OpenAI, Anthropic, Groq, Gemini, xAI).
    """
    llm = ChatLiteLLM(
        model=model,
        streaming=True,
        request_timeout=settings.llm_timeout_s,
    )
    return create_react_agent(llm, _make_tools(settings))


def dicts_to_lc(messages: list[dict[str, Any]]) -> list[BaseMessage]:
    """Convert plain-dict messages (LiteLLM / OpenAI wire format) to the
    LangChain message objects LangGraph expects."""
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
                    }
                    for tc in raw_tool_calls
                ]
                result.append(AIMessage(content=content, tool_calls=lc_calls))
            else:
                result.append(AIMessage(content=content))
        elif role == "tool":
            result.append(
                ToolMessage(content=content, tool_call_id=m.get("tool_call_id", ""))
            )
    return result
