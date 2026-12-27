"""agent_plain.py: the ORIGINAL agent loop in plain Python (kept for comparison).

The loop:
  1. send the conversation + tool list to the AI
  2. if the AI asks for tools, run them (tools.py) and add the results
  3. repeat until the AI calls finish, stops asking for tools,
     or we hit MAX_AGENT_STEPS
"""

import json
import os

from dotenv import load_dotenv

import database as db
import followups
import tools
from prompts import SYSTEM_PROMPT, build_task

DEFAULT_MODEL = "openai/gpt-oss-120b"


def make_client():
    """Create the Groq client from .env. The key never appears in code."""
    load_dotenv()
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key or key == "put-your-key-here":
        raise RuntimeError("GROQ_API_KEY is missing. Add it to your .env file.")
    from groq import Groq  # imported here so tests never need the package
    return Groq(api_key=key)


def _assistant_message(msg, calls):
    """Copy the AI's reply into a plain dict we can send back next turn."""
    out = {"role": "assistant", "content": msg.content or ""}
    if calls:
        out["tool_calls"] = [{"id": c.id, "type": "function",
                              "function": {"name": c.function.name,
                                           "arguments": c.function.arguments}}
                             for c in calls]
    return out


def run_agent(conn, invoice_no, today, client=None, model=None, max_steps=None):
    """Run the agent on one invoice. Returns {finished, steps, summary}."""
    load_dotenv()
    if db.get_invoice(conn, invoice_no) is None:
        raise ValueError(f"no invoice {invoice_no}")
    client = client or make_client()
    model = model or os.getenv("GROQ_MODEL", DEFAULT_MODEL)
    max_steps = max_steps or int(os.getenv("MAX_AGENT_STEPS", "8"))

    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_task(invoice_no, today)}]
    db.log_action(conn, "agent", "run_start",
                  f"owner started a run (limit {max_steps} steps)", invoice_no)
    outcome = {"finished": False, "steps": 0, "summary": ""}

    for step in range(1, max_steps + 1):
        outcome["steps"] = step
        try:
            response = client.chat.completions.create(
                model=model, messages=messages, tools=tools.TOOL_SCHEMAS,
                tool_choice="auto", temperature=0.2)
        except Exception as e:  # network, rate limit (429), bad tool call...
            db.log_action(conn, "agent", "ai_error", "AI call failed; stopped safely",
                          invoice_no, str(e)[:500])
            outcome["summary"] = f"AI error: {e}"
            break

        msg = response.choices[0].message
        calls = msg.tool_calls or []
        messages.append(_assistant_message(msg, calls))

        if not calls:  # the AI answered in plain text: treat as done
            outcome.update(finished=True, summary=msg.content or "")
            break

        for call in calls:
            result = tools.run_tool(conn, invoice_no, today,
                                    call.function.name, call.function.arguments)
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "name": call.function.name,
                             "content": json.dumps(result)})
            if call.function.name == "finish" and "error" not in result:
                outcome.update(finished=True, summary=result["summary"])
        if outcome["finished"]:
            break
    else:
        # The loop used every step without finishing: stop and tell the owner.
        db.log_action(conn, "system", "ask_owner", f"step limit of {max_steps} reached",
                      invoice_no, json.dumps({"question": "The agent hit its step "
                                              "limit. Please review this invoice."}))
        outcome["summary"] = "Stopped: step limit reached."

    db.log_action(conn, "agent", "run_end", outcome["summary"][:300] or "no summary",
                  invoice_no, json.dumps({"steps": outcome["steps"]}))
    followups.refresh_status(conn, invoice_no)
    return outcome
