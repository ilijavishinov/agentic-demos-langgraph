"""An agent whose tools come from two MCP servers, with a search instead of 16 definitions."""

import json
import logging
import re
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal, NotRequired

from fastmcp import FastMCP
from langchain.mcp import MCPAdapter
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import interrupt

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach
from langgraph_lab.mcp_servers import calendar, shop
from langgraph_lab.models import call

logging.getLogger("fastmcp").setLevel(logging.CRITICAL)

# Our own list, not the hints of the server. A server that lies must not get around the question.
READ_ONLY = {
    *("shop_get_order", "shop_list_orders", "shop_search_products", "shop_stock_level"),
    *("shop_shipping_price", "calendar_free_times", "calendar_list_events"),
    *("calendar_find_colleague", "calendar_list_rooms"),
}
SYSTEM = "You are an office assistant. Use tools for facts. Answer in one or two sentences."
SEARCH_HINT = (
    " You start with the tool find_tools only. Describe there what you need, "
    "and the tools that fit appear in your next turn."
)


class State(MessagesState):
    catalogue: NotRequired[list[dict[str, Any]]]
    loaded: NotRequired[list[str]]


@tool
def find_tools(need: str) -> str:
    """Search the catalogue for tools. Say in a few words what you want to do, one need per call."""
    raise NotImplementedError  # The node `act` answers it, because it changes the state.


@asynccontextmanager
async def connection(kind: str) -> AsyncIterator[dict[str, Any]]:
    """Opens a session with both servers and gives their tools by name."""
    if kind == "process":
        # Each server is a program of its own and talks JSON-RPC over stdin and stdout.
        names = ("shop", "calendar")
        run = {
            n: {"command": sys.executable, "args": ["-m", f"langgraph_lab.mcp_servers.{n}"]}
            for n in names
        }
        target: Any = {"mcpServers": run}
    else:
        target = FastMCP("office")
        target.mount(shop.server, namespace="shop")
        target.mount(calendar.server, namespace="calendar")
    async with MCPAdapter(target) as adapter:
        yield {t.name: t for t in await adapter.list_tools()}


def as_definition(item: Any) -> dict[str, Any]:
    """What the model reads about a tool."""
    return {"name": item.name, "description": item.description, "input_schema": item.args_schema}


def search(catalogue: list[dict[str, Any]], need: str, limit: int = 2) -> list[str]:
    """Counts shared words. Real tool search uses BM25 or embeddings."""

    def words(text: str) -> set[str]:
        return {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", text.lower())}

    def score(entry: dict[str, Any]) -> int:
        named = words(entry["name"].replace("_", " "))
        return len(words(need) & words(entry["description"])) + 2 * len(words(need) & named)

    ranked = sorted(catalogue, key=score, reverse=True)
    return [entry["name"] for entry in ranked[:limit] if score(entry)]


def build(setup: Setup) -> Built:
    model = setup.model(play_agent)
    kind, searching = setup.options["connection"], setup.options["tools"] == "search"

    async def connect(state: State) -> dict:
        """The client asks each server what it offers. Nobody wrote these tools into the agent."""
        async with connection(kind) as tools:
            catalogue = [as_definition(t) for t in tools.values()]
        teach(f"Two servers offer {len(catalogue)} tools.", "mcp")
        # Only plain data goes into the state. An open connection cannot be saved in a checkpoint.
        return {"catalogue": catalogue, "loaded": [] if searching else [*tools]}

    async def agent(state: State) -> dict:
        definitions = [t for t in state["catalogue"] if t["name"] in state["loaded"]]
        size = len(json.dumps(definitions)) // 4
        teach(
            f"This call carries {len(definitions)} MCP tool definitions, about {size} tokens.",
            "tool-search",
        )
        functions: list[Any] = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["input_schema"],
                },
            }
            for t in definitions
        ]
        if searching:
            functions.append(find_tools)
        system = SystemMessage(SYSTEM + (SEARCH_HINT if searching else ""))
        reply = await model.bind_tools(functions).ainvoke([system, *state["messages"]])
        return {"messages": [reply]}

    def go_on(state: State) -> Literal["act", "__end__"]:
        return "act" if state["messages"][-1].tool_calls else END

    async def act(state: State) -> dict:
        calls = state["messages"][-1].tool_calls
        # Ask first. This node starts again after the answer, so nothing may have happened yet.
        writes = [c for c in calls if c["name"] not in READ_ONLY and c["name"] != "find_tools"]
        allowed = True
        if writes:
            reply = interrupt(
                {
                    "question": "The agent wants to change something. Allow it?",
                    "details": {c["name"]: json.dumps(c["args"]) for c in writes},
                    "actions": ["approve", "reject"],
                }
            )
            allowed = reply["action"] == "approve"
        results, loaded = [], list(state["loaded"])
        for c in (c for c in calls if c["name"] == "find_tools"):
            found = search(state["catalogue"], c["args"].get("need", ""))
            loaded += [name for name in found if name not in loaded]
            text = f"Loaded: {', '.join(found)}" if found else "No tool fits. Use other words."
            results.append(ToolMessage(text, tool_call_id=c["id"], name="find_tools"))
        others = [c for c in calls if c["name"] != "find_tools"]
        if others and (allowed or len(others) > len(writes)):
            # A new session for each step. After a pause this may be another process.
            async with connection(kind) as tools:
                for c in others:
                    if c in writes and not allowed:
                        continue
                    if c["name"] not in tools:
                        text = f"There is no tool {c['name']}."
                        results.append(ToolMessage(text, tool_call_id=c["id"], status="error"))
                        continue
                    results.append(await tools[c["name"]].ainvoke({**c, "type": "tool_call"}))
        if not allowed:
            text = "The person did not allow this."
            results += [
                ToolMessage(text, tool_call_id=c["id"], name=c["name"], status="error")
                for c in writes
            ]
        return {"messages": results, "loaded": loaded}

    graph = StateGraph(State)
    for node in (connect, agent, act):
        graph.add_node(node)
    graph.add_edge(START, "connect")
    graph.add_edge("connect", "agent")
    graph.add_conditional_edges("agent", go_on)
    graph.add_edge("act", "agent")
    return Built(graph.compile(checkpointer=setup.checkpointer))


# ---------------------------------------------------------------- The simulated model
def play_agent(messages: list) -> AIMessage:
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    question = messages[start].text
    results = {m.name: m for m in messages[start:] if isinstance(m, ToolMessage)}
    order = re.search(r"A-\d+", question)
    day = re.search(r"thursday|friday", question, re.IGNORECASE)
    booking = "book" in question.lower()
    if "find_tools" in messages[0].text and "find_tools" not in results:
        needs = ["status of an order"] if order else []
        if day:
            needs.append("add an entry to the calendar" if booking else "free times in calendar")
        return AIMessage("", tool_calls=[call("find_tools", need=n) for n in needs])
    calls = []
    if order and "shop_get_order" not in results:
        calls.append(call("shop_get_order", order_id=order.group()))
    if day and booking and "calendar_create_event" not in results:
        time = re.search(r"\d\d:\d\d", question)
        title = f"Delivery of {order.group()}" if order else "Appointment"
        args = {"day": day.group(), "time": time.group() if time else "09:00", "title": title}
        calls.append(call("calendar_create_event", **args))
    elif day and not booking and "calendar_free_times" not in results:
        calls.append(call("calendar_free_times", day=day.group()))
    if calls:
        return AIMessage("", tool_calls=calls)
    parts = [m.text for name, m in results.items() if name != "find_tools"]
    return AIMessage(" ".join(f"{p.rstrip('.')}." for p in parts) or "Ask me about an order.")


LAB = Lab(
    id="mcp",
    title="MCP tools",
    group="Agents and orchestration",
    summary="The tools live in two MCP servers. Load all definitions, or let the agent search.",
    concepts=["mcp", "tool-search", "tool-calling", "tool-error", "interrupt", "least-privilege"],
    build=build,
    to_input=lambda text: {"messages": [HumanMessage(text)]},
    answer=lambda values: values["messages"][-1].text,
    placeholder="Ask about order A-7 or about Friday",
    options=[
        Option("tools", "Definitions", [("all", "all at once"), ("search", "tool search")]),
        Option(
            "connection", "Servers", [("memory", "in this process"), ("process", "own process")]
        ),
    ],
    tries=[
        Try(
            "All definitions at once",
            "Where is order A-7, and when am I free on Friday?",
            "Steps shows how many tokens the 16 definitions cost in every single call.",
        ),
        Try(
            "The same with tool search",
            "Where is order A-7, and when am I free on Friday?",
            "One more model call, but only the tools that fit are loaded.",
            {"tools": "search"},
        ),
        Try(
            "Servers as own programs",
            "Where is order A-7, and when am I free on Friday?",
            "The answer is the same. Trace shows what starting and connecting costs.",
            {"connection": "process"},
        ),
        Try(
            "A tool that writes",
            "Book the delivery of A-7 on Friday at 14:00",
            "MCP only transports the call. The question to you comes from this graph.",
        ),
        Try(
            "An error from the server",
            "Where is order A-99?",
            "It arrives as a tool message with the status `error`, and the agent can read it.",
        ),
    ],
)
