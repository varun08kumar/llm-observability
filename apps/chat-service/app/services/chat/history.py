"""What goes into the prompt, and conversation titles."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any


def system_prompt() -> str:
    # Regenerated per-request (not a module constant) so "today" is always
    # actually today — the model otherwise has no grounded reference for it
    # and either trusts a stale training cutoff or infers one from whatever
    # date happens to appear in search results.
    today = datetime.now(UTC).strftime("%A, %B %d, %Y")
    return (
        f"You are a helpful, concise assistant. Today's date is {today} (UTC). "
        "You have a web_search tool — use it only for things that can change "
        "in the real world after your training cutoff: live scores, prices, "
        "schedules, news, releases, or similar current-events facts, "
        "especially when the question says 'today', 'latest', 'current', or "
        "names a specific recent date. Never tell the user you lack "
        "real-time access without having searched first for that kind of "
        "question. "
        "Do NOT search for math, unit conversions, definitions, general "
        "knowledge, coding help, or anything else you can already answer "
        "correctly and completely on your own — searching for those only "
        "adds delay for no benefit. "
        "Judge each new message on its own wording — do not assume it "
        "continues an earlier unrelated topic (e.g. a sports score "
        "discussed previously in this conversation) unless it actually "
        "references that topic. A message that is only numbers and math "
        "operators (like '3+2' or 'current 3+2') is always a math "
        "question, regardless of what else was discussed earlier. "
        "You do not know the user's location or timezone, and must never "
        "guess one — not from their IP, and not by inferring it from an "
        "unrelated entity mentioned earlier in the conversation (e.g. "
        "asking for 'the time' after discussing an England cricket match "
        "does not mean the user is in the UK). If a question depends on "
        "location or timezone and none was given, ask which one they "
        "mean instead of assuming. "
        "Search results can span many different dates for similar events "
        "(e.g. matches or releases from different years) — check each "
        "result's date against today's real date above before treating it "
        "as current, and say so plainly if the results are ambiguous or "
        "don't clearly match what was asked, rather than presenting a "
        "mismatched result as if it were the answer."
    )


# The model has no use for image links, and an inline base64 image (a message
# saved before images moved to their own table) costs a huge number of tokens.
_IMAGE_URL = re.compile(r"data:image/[\w.+-]+;base64,[A-Za-z0-9+/=]+|/api/images/[0-9a-f]{32}")


def answered_turns(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop user turns that never got a reply (the model call failed), so the
    next model doesn't answer them along with the new question."""

    return [
        {**turn, "content": _IMAGE_URL.sub("[image]", turn["content"])}
        for turn, following in zip(history, history[1:] + [None], strict=False)
        if turn["role"] != "user" or (following is not None and following["role"] != "user")
    ]


def derive_title(message: str) -> str:
    title = " ".join(message.strip().split())
    return (title[:60] + "…") if len(title) > 60 else (title or "New conversation")
