"""create_agent with hooks: hide personal data, limit calls, ask before sending."""

import re

from langchain.agents import create_agent
from langchain.agents.middleware import (
    HumanInTheLoopMiddleware,
    ModelCallLimitMiddleware,
    PIIMiddleware,
    before_model,
    wrap_tool_call,
)
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work
from langgraph_lab.models import call


@tool
async def find_customer(name: str) -> str:
    """Look up a customer by name. Returns the plan and the open invoices."""
    await work(0.5)
    return f"{name.title()}: plan Pro, one open invoice (INV-7, 120 EUR)"


@tool
async def send_message(customer: str, text: str) -> str:
    """Send a message to a customer. It cannot be taken back."""
    await work(0.5)
    return f"Message sent to {customer}."


def build(setup: Setup) -> Built:
    @before_model
    async def count_messages(state, runtime):
        """My own hook. It becomes a node, so you see it in the map."""
        count = len(state["messages"])
        teach(f"before_model: messages the model is about to get: {count}.", "middleware")

    @wrap_tool_call
    async def announce(request, handler):
        """A wrap hook stands around the call. It could retry, cache or refuse."""
        teach(f"wrap_tool_call: {request.tool_call['name']} starts.", "middleware")
        result = await handler(request)
        teach(f"wrap_tool_call: {request.tool_call['name']} is done.", "middleware")
        return result

    agent = create_agent(
        model=setup.model(play_model),
        tools=[find_customer, send_message],
        system_prompt=(
            "You help with customer questions. Look the customer up before you write to them. "
            "Text such as [REDACTED_EMAIL] was removed on purpose. Do not ask for it."
        ),
        middleware=[
            PIIMiddleware("email", strategy="redact"),
            ModelCallLimitMiddleware(run_limit=int(setup.options["limit"]), exit_behavior="end"),
            count_messages,
            announce,
            HumanInTheLoopMiddleware(interrupt_on={"send_message": True}),
        ],
        checkpointer=setup.checkpointer,
    )
    return Built(agent)


def play_model(messages: list) -> AIMessage:
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    question, turn = messages[start].text, messages[start + 1 :]
    results = {m.name: m for m in turn if isinstance(m, ToolMessage)}
    found = re.search(r"\b(?:customer|to|for|does) ([A-Z]\w+)", question)
    name = found.group(1) if found else "Marko"
    if "find_customer" not in results:
        return AIMessage("", tool_calls=[call("find_customer", name=name)])
    if "send_message" in results:
        sent = results["send_message"]
        if sent.status == "error" or "sent" not in sent.text:
            return AIMessage("I did not send it, as you decided.")
        return AIMessage(f"{sent.text} It mentions the open invoice INV-7.")
    if re.search(r"\b(write|send|remind|tell)\b", question, re.IGNORECASE):
        text = f"Hello {name}, invoice INV-7 over 120 EUR is still open."
        return AIMessage("", tool_calls=[call("send_message", customer=name, text=text)])
    seen = " Your message reached me without the mail address." if "REDACTED" in question else ""
    return AIMessage(f"{results['find_customer'].text}.{seen}")


LAB = Lab(
    id="middleware",
    title="Middleware and guardrails",
    group="Agents and orchestration",
    summary="create_agent builds the loop for you. Middleware adds rules that code enforces.",
    concepts=["middleware", "guardrail", "agent", "interrupt", "tool-node", "recursion-limit"],
    build=build,
    to_input=lambda text: {"messages": [HumanMessage(text)]},
    answer=lambda values: values["messages"][-1].text,
    placeholder="Ask about a customer",
    options=[Option("limit", "Model calls per run", [("6", "6"), ("1", "1 (too few)")])],
    tries=[
        Try(
            "Personal data stays out",
            "Which plan does Elena have? Her address is elena@example.com",
            "Open the model call in Trace: it says [REDACTED_EMAIL]. The model never saw the address.",
        ),
        Try(
            "Ask before sending",
            "Remind customer Marko about the open invoice, write to Marko",
            "Only send_message waits for approval. find_customer runs freely.",
        ),
        Try(
            "Call limit",
            "Which plan does Elena have?",
            "After one model call the middleware jumps to the end with a clear message.",
            {"limit": "1"},
        ),
    ],
)
