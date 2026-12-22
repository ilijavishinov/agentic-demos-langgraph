"""Agents that pass the conversation to each other. The active one talks to the person."""

import re
from typing import Literal, NotRequired

from langchain.agents import create_agent
from langchain.tools import ToolRuntime
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import Command

from langgraph_lab.core import Built, Lab, Setup, Try, teach, work
from langgraph_lab.models import call


class State(MessagesState):
    active_agent: NotRequired[Literal["reception", "billing", "technical"]]


def handoff_to(target: str, when: str):
    @tool(f"transfer_to_{target}", description=f"Hand the conversation to {target}. {when}")
    async def transfer(runtime: ToolRuntime) -> Command:
        # The history must stay valid: the tool call and its answer travel together.
        asked = runtime.state["messages"][-1]
        answered = ToolMessage(f"Transferred to {target}.", tool_call_id=runtime.tool_call_id)
        teach(f"Command.PARENT leaves the inner graph and jumps to `{target}`.", "handoff")
        return Command(
            goto=target,
            graph=Command.PARENT,
            update={"active_agent": target, "messages": [asked, answered]},
        )

    return transfer


@tool
async def invoice_status(number: str) -> str:
    """Status of an invoice, for example INV-7."""
    await work(0.6)
    return f"{number} over 120 EUR was charged twice. One charge can be returned."


@tool
async def service_status() -> str:
    """Whether the service works at the moment."""
    await work(0.6)
    return "All systems work. Logins were slow until 09:30."


def build(setup: Setup) -> Built:
    to_billing = handoff_to("billing", "For invoices, payments and refunds.")
    to_technical = handoff_to("technical", "For errors, logins and outages.")
    agents = {
        "reception": create_agent(
            setup.model(play_reception),
            [to_billing, to_technical],
            system_prompt="You are the reception. Greet, and transfer when a specialist fits.",
        ),
        "billing": create_agent(
            setup.model(play_billing),
            [invoice_status, to_technical],
            system_prompt="You are billing. Answer invoice questions. Transfer technical ones.",
        ),
        "technical": create_agent(
            setup.model(play_technical),
            [service_status, to_billing],
            system_prompt="You are technical support. Transfer questions about money.",
        ),
    }

    def who_is_active(state: State) -> Literal["reception", "billing", "technical"]:
        """The next message goes to whoever has the conversation, not back to reception."""
        return state.get("active_agent") or "reception"

    graph = StateGraph(State)
    for name, agent in agents.items():
        # `destinations` only helps the drawing. The jump itself comes from the Command.
        others = tuple(other for other in agents if other not in (name, "reception"))
        graph.add_node(name, agent, destinations=others)
        graph.add_edge(name, END)
    graph.add_conditional_edges(START, who_is_active)
    return Built(
        graph.compile(checkpointer=setup.checkpointer),
        dict(agents),
        extra_edges=[(name, END) for name in agents],
    )


def _last_question(messages: list) -> str:
    return next(m.text for m in reversed(messages) if isinstance(m, HumanMessage)).lower()


def _is_money(text: str) -> bool:
    return bool(re.search(r"invoice|charge|pay|refund|money|inv-", text))


def _is_technical(text: str) -> bool:
    return bool(re.search(r"log ?in|error|slow|down|crash|password", text))


def play_reception(messages: list) -> AIMessage:
    question = _last_question(messages)
    if _is_money(question):
        return AIMessage("", tool_calls=[call("transfer_to_billing")])
    if _is_technical(question):
        return AIMessage("", tool_calls=[call("transfer_to_technical")])
    return AIMessage("Reception here. Is it about an invoice or about a technical problem?")


def play_billing(messages: list) -> AIMessage:
    last, question = messages[-1], _last_question(messages)
    if isinstance(last, ToolMessage) and "INV-" in last.text:
        return AIMessage(f"Billing here. {last.text} Shall I return it?")
    if _is_technical(question) and not _is_money(question):
        return AIMessage("", tool_calls=[call("transfer_to_technical")])
    if "yes" in question:
        return AIMessage("Billing here. Done, 120 EUR are on the way back.")
    return AIMessage("", tool_calls=[call("invoice_status", number="INV-7")])


def play_technical(messages: list) -> AIMessage:
    last, question = messages[-1], _last_question(messages)
    if isinstance(last, ToolMessage) and "systems" in last.text:
        return AIMessage(f"Technical support here. {last.text} Please try again now.")
    if _is_money(question):
        return AIMessage("", tool_calls=[call("transfer_to_billing")])
    return AIMessage("", tool_calls=[call("service_status")])


LAB = Lab(
    id="handoffs",
    title="Handoffs",
    group="Agents and orchestration",
    summary="Reception passes you to billing or support, and that agent keeps the conversation.",
    concepts=["handoff", "command", "messages", "subgraph-as-node", "thread"],
    build=build,
    to_input=lambda text: {"messages": [HumanMessage(text)]},
    answer=lambda values: values["messages"][-1].text,
    placeholder="Describe your problem",
    tries=[
        Try(
            "1. Get transferred",
            "I was charged twice for invoice INV-7",
            "Reception calls a tool that returns a Command. `active_agent` becomes billing.",
        ),
        Try(
            "2. Stay with billing",
            "Yes please",
            "Same thread: START goes straight to billing. No reception, no second classification.",
            same_thread=True,
        ),
        Try(
            "3. Move on",
            "Also, my login is slow",
            "Billing hands over to technical. Agents reach each other without a supervisor.",
            same_thread=True,
        ),
    ],
)
