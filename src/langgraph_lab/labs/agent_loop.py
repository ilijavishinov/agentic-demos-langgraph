"""An agent built by hand: a model node, a tool node, and an edge that loops between them."""

import ast
import operator
import re
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from langgraph_lab.core import Built, Lab, Option, Setup, Try, work
from langgraph_lab.models import call

WEATHER = {"skopje": "4 °C, fog", "lisbon": "16 °C, sun", "oslo": "-6 °C, snow"}
OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


@tool
async def calculate(expression: str) -> str:
    """Work out an arithmetic expression with + - * / and brackets, such as (3 + 4) * 2."""

    def value(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](value(node.left), value(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -value(node.operand)
        raise ValueError("Only numbers and + - * / are allowed.")

    await work(0.5)
    return f"{value(ast.parse(expression, mode='eval').body):g}"


@tool
async def weather(city: str) -> str:
    """Current weather in a city. Known cities: Skopje, Lisbon, Oslo. Use the English name."""
    await work(0.9)
    if city.lower() not in WEATHER:
        raise ValueError(f"No station called {city!r}. Known: Skopje, Lisbon, Oslo.")
    return WEATHER[city.lower()]


TOOLS = [calculate, weather]
INSTRUCTIONS = SystemMessage(
    "Answer briefly. Use the tools for sums and weather instead of guessing. "
    "If a tool reports an error you can fix, correct the call and try again."
)


def build(setup: Setup) -> Built:
    model = setup.model(play_model).bind_tools(TOOLS)

    async def agent(state: MessagesState) -> dict:
        return {"messages": [await model.ainvoke([INSTRUCTIONS, *state["messages"]])]}

    def route(state: MessagesState) -> Literal["tools", "__end__"]:
        """The whole idea of an agent: the model's own output decides whether to go on."""
        return "tools" if state["messages"][-1].tool_calls else END

    graph = StateGraph(MessagesState)
    graph.add_node(agent)
    # Runs all requested tools at the same time. With `handle_tool_errors` an exception becomes
    # a ToolMessage, so the model can read the error and correct itself.
    graph.add_node("tools", ToolNode(TOOLS, handle_tool_errors=lambda e: f"Error: {e}"))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route)
    graph.add_edge("tools", "agent")
    return Built(graph.compile(checkpointer=setup.checkpointer))


def play_model(messages: list) -> AIMessage:
    """The simulated model: finds sums and cities in the question, then reports the results."""
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    question, turn = messages[start].text, messages[start + 1 :]
    results = [m for m in turn if isinstance(m, ToolMessage)]
    failed = [m for m in turn[-1:] if isinstance(m, ToolMessage) and "Error" in m.text]
    if failed and "Скопје" in failed[0].text:
        return AIMessage(
            "The station uses the English name.", tool_calls=[call("weather", city="Skopje")]
        )
    if results:
        return AIMessage(
            "Here is what I found: "
            + "; ".join(m.text for m in results if "Error" not in m.text)
            + "."
        )
    calls = [
        call("calculate", expression=found.strip())
        for found in re.findall(r"[\d(][\d\s.+\-*/()]*[+\-*/][\d\s.+\-*/()]*[\d)]", question)
    ]
    cities = [*WEATHER, "скопје"]
    calls += [call("weather", city=c.title()) for c in cities if c in question.lower()]
    if calls:
        return AIMessage("", tool_calls=calls)
    return AIMessage(
        "I can add up numbers and look up the weather in Skopje, Lisbon and Oslo. "
        "I needed no tool for this answer, so the loop ended after one model call."
    )


LAB = Lab(
    id="agent-loop",
    title="Agent loop from scratch",
    group="Foundations",
    summary="The model asks for tools, a node runs them, and the results go back to the model.",
    concepts=[
        "agent",
        "tool-calling",
        "conditional-edge",
        "messages",
        "tool-node",
        "tool-error",
        "recursion-limit",
        "streaming",
    ],
    build=build,
    to_input=lambda text: {"messages": [HumanMessage(text)]},
    answer=lambda values: values["messages"][-1].text,
    placeholder="Ask for a sum or the weather",
    recursion_limit=lambda options: int(options["limit"]),
    options=[Option("limit", "Recursion limit", [("25", "25 super-steps"), ("2", "2 (too low)")])],
    tries=[
        Try(
            "Two tools at once",
            "What is (18 + 24) * 3, and what is the weather in Lisbon?",
            "One model reply holds two tool calls. In Trace their bars overlap.",
        ),
        Try(
            "The model fixes its own mistake",
            "What is the weather in Скопје?",
            "The tool fails, the error goes to the model as a message, and the next call works.",
        ),
        Try(
            "No tool needed",
            "Hello! What can you do?",
            "`route` sees no tool calls and goes straight to END.",
        ),
        Try(
            "Hit the recursion limit",
            "What is 7 * 6?",
            "The loop needs three super-steps and may take only two: GraphRecursionError.",
            {"limit": "2"},
        ),
    ],
)
