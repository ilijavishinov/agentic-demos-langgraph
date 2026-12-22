"""Three reviewers work at the same time and write to the same key of the state."""

import operator
from typing import Annotated, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work


def highest(old: int, new: int) -> int:
    """Any function (old, new) -> merged can be a reducer.

    The built-in `max` itself cannot: LangGraph reads the signature, and `max` has none.
    """
    return max(old, new)


class Input(TypedDict):
    change: str


class Output(TypedDict):
    verdict: str


class Review(TypedDict):
    change: str
    # Without a reducer a key holds the last value, so only one node per super-step may write it.
    # With `operator.add` LangGraph joins the lists that parallel nodes return.
    notes: Annotated[list[str], operator.add]
    risk: Annotated[int, highest]
    verdict: NotRequired[str]


class ReviewWithoutReducer(TypedDict):
    change: str
    notes: list[str]
    risk: Annotated[int, highest]
    verdict: NotRequired[str]


async def security(state: Review) -> dict:
    await work(0.9)
    risky = any(word in state["change"].lower() for word in ("password", "login", "sql", "token"))
    # Return only what changes. Never edit `state` in place.
    return {"notes": [f"Security: {'touches secrets' if risky else 'fine'}"], "risk": 3 * risky}


async def performance(state: Review) -> dict:
    await work(0.5)
    slow = "loop" in state["change"].lower()
    return {"notes": [f"Performance: {'check the loop' if slow else 'fine'}"], "risk": 2 * slow}


async def style(state: Review) -> dict:
    await work(0.3)
    return {"notes": ["Style: fine"], "risk": 0}


async def decide(state: Review) -> dict:
    teach("`decide` waits for all three, because three edges end in it.", "super-step")
    await work(0.4)
    word = "Needs a second look" if state["risk"] >= 2 else "Approved"
    return {
        "verdict": f"{word}. " + "; ".join(state["notes"]) + f". Highest risk: {state['risk']}."
    }


def build(setup: Setup) -> Built:
    schema = Review if setup.options["reducer"] == "add" else ReviewWithoutReducer
    graph = StateGraph(schema, input_schema=Input, output_schema=Output)
    for node in (security, performance, style):
        # LangGraph would take the input type from the function's hint, which is always `Review`.
        graph.add_node(node, input_schema=schema)
        graph.add_edge(START, node.__name__)
    graph.add_node(decide, input_schema=schema)
    graph.add_edge(["security", "performance", "style"], "decide")
    graph.add_edge("decide", END)
    return Built(graph.compile(checkpointer=setup.checkpointer))


LAB = Lab(
    id="state-reducers",
    title="State and reducers",
    group="Foundations",
    summary="Three nodes run in parallel and write to one key. A reducer decides how to merge.",
    concepts=["state", "node", "edge", "reducer", "super-step", "parallel", "input-output-schema"],
    build=build,
    to_input=lambda text: {"change": text},
    answer=lambda values: values.get("verdict", ""),
    placeholder="Describe a code change",
    options=[
        Option("reducer", "Reducer on notes", [("add", "operator.add"), ("none", "none (breaks)")])
    ],
    tries=[
        Try(
            "Review a change",
            "Add a login form that checks the password in a loop",
            "Three nodes light up together. In State, `notes` keeps all three results.",
        ),
        Try(
            "Remove the reducer",
            "Add a login form that checks the password in a loop",
            "InvalidUpdateError: three values for one key in one super-step, and no rule to merge.",
            {"reducer": "none"},
        ),
        Try(
            "Same thread, second message",
            "Rename a variable",
            "The new input meets the old state: `notes` grows to six, and `risk` keeps its maximum.",
            same_thread=True,
        ),
    ],
)
