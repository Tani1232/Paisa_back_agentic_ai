"""agent.py: the agent, built as a LangGraph graph.

The same loop as agent_plain.py, drawn as a graph:

    START -> call_model --(asked for tools)--> run_tools --(more to do)--> call_model
                 |                                 |
                 +--(done or AI error)--> END      +--(finish called)--> END
                                                   +--(out of steps)--> step_limit -> END

LangGraph moves a shared "state" dict between the nodes. Each node returns
only the keys it changes. The AI is still called with the Groq SDK, and the
tools, money checks and approval lock are unchanged.
"""

import json
import operator
import os
from typing import Annotated

from dotenv import load_dotenv
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

import database as db
import followups
import tools
from prompts import SYSTEM_PROMPT, build_task

DEFAULT_MODEL = "openai/gpt-oss-120b"


class AgentState(TypedDict):
    """Everything the graph remembers during one run."""
    # operator.add = new messages are APPENDED to the list, not replacing it
    messages: Annotated[list, operator.add]
    steps: int          # how many times we have asked the AI
    finished: bool      # True once the AI is done
    summary: str        # one line for the owner


def make_client():
    """Create the Groq client from .env. The key never appears in code."""
    load_dotenv()
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key or key == "put-your-key-here":
        raise RuntimeError("GROQ_API_KEY is missing. Add it to your .env file.")
    from groq import Groq  # imported here so tests never need the package
    return Groq(api_key=key)


def _assistant_message(msg):
    """Copy the AI's reply into a plain dict we can send back next turn."""
    out = {"role": "assistant", "content": msg.content or ""}
    if msg.tool_calls:
        out["tool_calls"] = [{"id": c.id, "type": "function",
                              "function": {"name": c.function.name,
                                           "arguments": c.function.arguments}}
                             for c in msg.tool_calls]
    return out


def build_graph(conn, client, model, invoice_no, today, max_steps):
    """Wire up the nodes for one run. The nodes reach conn, client etc.
    through this function's variables (a "closure"), so the state holds only
    plain data."""

    # ---------- nodes: each takes the state, returns what changed ----------

    def call_model(state):
        """Ask the AI what to do next."""
        step = state["steps"] + 1
        try:
            response = client.chat.completions.create(
                model=model, messages=state["messages"], tools=tools.TOOL_SCHEMAS,
                tool_choice="auto", temperature=0.2)
        except Exception as e:  # network, rate limit (429), bad tool call...
            db.log_action(conn, "agent", "ai_error", "AI call failed; stopped safely",
                          invoice_no, str(e)[:500])
            return {"steps": step, "summary": f"AI error: {e}"}
        msg = response.choices[0].message
        update = {"steps": step, "messages": [_assistant_message(msg)]}
        if not msg.tool_calls:  # plain-text answer: treat as done
            update.update(finished=True, summary=msg.content or "")
        return update

    def run_tools(state):
        """Run every tool the AI asked for and add the results."""
        update = {"messages": []}
        for call in state["messages"][-1]["tool_calls"]:
            name = call["function"]["name"]
            result = tools.run_tool(conn, invoice_no, today, name,
                                    call["function"]["arguments"])
            update["messages"].append({"role": "tool", "tool_call_id": call["id"],
                                       "name": name, "content": json.dumps(result)})
            if name == "finish" and "error" not in result:
                update.update(finished=True, summary=result["summary"])
        return update

    def step_limit(state):
        """Out of steps without finishing: stop and hand over to the owner."""
        db.log_action(conn, "system", "ask_owner", f"step limit of {max_steps} reached",
                      invoice_no, json.dumps({"question": "The agent hit its step "
                                              "limit. Please review this invoice."}))
        return {"summary": "Stopped: step limit reached."}

    # ---------- routers: decide which node runs next ----------

    def after_model(state):
        last = state["messages"][-1] if state["messages"] else {}
        if state["finished"] or not last.get("tool_calls"):
            return END  # done, or the AI call failed
        return "run_tools"

    def after_tools(state):
        if state["finished"]:
            return END
        if state["steps"] >= max_steps:
            return "step_limit"
        return "call_model"

    # ---------- the graph ----------
    graph = StateGraph(AgentState)
    graph.add_node("call_model", call_model)
    graph.add_node("run_tools", run_tools)
    graph.add_node("step_limit", step_limit)
    graph.add_edge(START, "call_model")
    graph.add_conditional_edges("call_model", after_model, ["run_tools", END])
    graph.add_conditional_edges("run_tools", after_tools,
                                ["call_model", "step_limit", END])
    graph.add_edge("step_limit", END)
    return graph.compile()


def run_agent(conn, invoice_no, today, client=None, model=None, max_steps=None):
    """Run the agent on one invoice. Returns {finished, steps, summary}."""
    load_dotenv()
    if db.get_invoice(conn, invoice_no) is None:
        raise ValueError(f"no invoice {invoice_no}")
    client = client or make_client()
    model = model or os.getenv("GROQ_MODEL", DEFAULT_MODEL)
    max_steps = max_steps or int(os.getenv("MAX_AGENT_STEPS", "8"))

    db.log_action(conn, "agent", "run_start",
                  f"owner started a run (limit {max_steps} steps)", invoice_no)
    graph = build_graph(conn, client, model, invoice_no, today, max_steps)
    start = {"messages": [{"role": "system", "content": SYSTEM_PROMPT},
                          {"role": "user", "content": build_task(invoice_no, today)}],
             "steps": 0, "finished": False, "summary": ""}
    try:
        # Our own step limit stops the run first. recursion_limit is a second
        # safety net: each step is 2 graph moves (call_model + run_tools).
        final = graph.invoke(start, {"recursion_limit": 2 * max_steps + 5})
    except GraphRecursionError:
        db.log_action(conn, "system", "ask_owner", "graph recursion limit reached",
                      invoice_no, json.dumps({"question": "The agent was stopped. "
                                              "Please review this invoice."}))
        final = {"finished": False, "steps": max_steps,
                 "summary": "Stopped: graph limit reached."}

    outcome = {"finished": final["finished"], "steps": final["steps"],
               "summary": final["summary"]}
    db.log_action(conn, "agent", "run_end", outcome["summary"][:300] or "no summary",
                  invoice_no, json.dumps({"steps": outcome["steps"]}))
    followups.refresh_status(conn, invoice_no)
    return outcome
