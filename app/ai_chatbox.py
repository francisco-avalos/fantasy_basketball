"""
ai_chatbox.py
─────────────
AI assistant module for the Fantasy Basketball Analytics dashboard.

"""

import os
import time
import anthropic


# ── Anthropic client (key read from env) ──────────────────────────────────────

client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
AI_EFFORT = os.environ.get('AI_EFFORT')
MODEL  = "claude-haiku-5-5"



try:
    from app.ai_prompt import SYSTEM_PROMPT                  # this machine only
except ImportError:
    SYSTEM_PROMPT = os.environ.get("AI_SYSTEM_PROMPT", "")   # Heroku




# ── Main call ─────────────────────────────────────────────────────────────────

MAX_TOOL_ROUNDS = 4
TIME_BUDGET = 27      # seconds; Heroku drops a request at 30

def ask_ai(user_message, context, chat_history=None, tools=None, run_tool=None):
    """Send the question to Claude, run any tools it asks for, and return its reply."""

    if not SYSTEM_PROMPT:
        return "The assistant is not set up yet: AI_SYSTEM_PROMPT is missing."

    system = f"{SYSTEM_PROMPT}\n<dashboard_data>\n{context}\n</dashboard_data>"
    messages = (chat_history or []) + [{"role": "user", "content": user_message}]
    deadline = time.monotonic() + TIME_BUDGET

    for round_no in range(MAX_TOOL_ROUNDS + 1):
        options = {}
        if tools:
            last = round_no == MAX_TOOL_ROUNDS
            options = {"tools": tools, "tool_choice": {"type": "none" if last else "auto"}}
        response = client.with_options(
            timeout=max(1, deadline - time.monotonic()), max_retries=0
        ).messages.create(
            model=MODEL,
            max_tokens=10000,                   # thinking counts toward this cap
            output_config={"effort": AI_EFFORT},   # Haiku 5.5 defaults to "medium"
            cache_control={"type": "ephemeral"},
            system=system,
            messages=messages,
            **options,
        )
        if response.stop_reason != "tool_use":
            break
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": b.id, **run_tool(b.name, b.input)}
            for b in response.content if b.type == "tool_use"
        ]})
    # Below used to eval different ai efforts
    # print(f"AI reply: {TIME_BUDGET - (deadline - time.monotonic()):.1f}s, rounds {round_no + 1}, "
    #       f"stop {response.stop_reason}, usage {response.usage}", flush=True)
    if response.stop_reason == "refusal":
        return ("Sorry, I can't help with that request. "
                "Try rephrasing your question about your team or free agents.")

    # Haiku 5.5 thinks by default, so the reply can start with thinking blocks;
    # keep only the text blocks.
    reply = "".join(b.text for b in response.content if b.type == "text").strip()

    if not reply:
        if response.stop_reason == "max_tokens":
            return "The answer ran out of room before it finished. Try a narrower question."
        return "I didn't get a reply that time. Please try again."

    return reply
