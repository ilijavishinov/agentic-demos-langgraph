"""Two ways to put a graph inside a graph, and three ways for it to remember."""

import operator
from typing import Annotated, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work


class Desk(TypedDict):
    """State of the parent graph."""

    question: str
    log: Annotated[list[str], operator.add]
    answer: NotRequired[str]


class Tidy(TypedDict):
    """Shares `question` with the parent, so the compiled graph can be a node directly."""

    question: str
    words: NotRequired[int]  # Not in the parent: it stays inside.


class TidyWithLog(Tidy):
    log: Annotated[list[str], operator.add]  # Also shared. This causes the duplicates.


class Expert(TypedDict):
    """Shares no key with the parent, so a node has to translate in both directions."""

    topic: str
    heard: Annotated[list[str], operator.add]
    reply: NotRequired[str]


def build(setup: Setup) -> Built:
    share_log = setup.options["log"] == "shared"

    async def trim(state: Tidy) -> dict:
        await work(0.4)
        update: dict = {"question": " ".join(state["question"].split()).rstrip("?") + "?"}
        return update | ({"log": ["tidied"]} if share_log else {})

    async def count(state: Tidy) -> dict:
        await work(0.3)
        return {"words": len(state["question"].split())}

    tidy = StateGraph(TidyWithLog if share_log else Tidy)
    tidy.add_sequence([trim, count])
    tidy.add_edge(START, "trim")
    tidy_graph = tidy.compile()

    async def listen(state: Expert) -> dict:
        await work(0.4)
        return {"heard": [state["topic"]]}

    async def reply(state: Expert) -> dict:
        await work(0.5)
        number = len(state["heard"])
        return {
            "reply": f"I remember {number} question{'s' * (number > 1)}: {' | '.join(state['heard'])}"
        }

    expert = StateGraph(Expert)
    expert.add_sequence([listen, reply])
    expert.add_edge(START, "listen")
    # None: fresh on each call. True: remembers on this thread. False: no checkpoints at all.
    expert_graph = expert.compile(
        checkpointer={"call": None, "thread": True, "none": False}[setup.options["memory"]]
    )

    async def receive(state: Desk) -> dict:
        await work(0.2)
        return {"log": ["received"]}

    async def ask_expert(state: Desk) -> dict:
        teach(
            "This node calls a graph with other keys: question becomes topic, reply becomes answer.",
            "subgraph-in-node",
        )
        result = await expert_graph.ainvoke({"topic": state["question"]})
        return {"answer": result["reply"], "log": ["expert asked"]}

    desk = StateGraph(Desk)
    desk.add_node(receive)
    desk.add_node("tidy", tidy_graph)  # The compiled graph is the node.
    desk.add_node(ask_expert)
    desk.add_edge(START, "receive")
    desk.add_edge("receive", "tidy")
    desk.add_edge("tidy", "ask_expert")
    desk.add_edge("ask_expert", END)
    return Built(
        desk.compile(checkpointer=setup.checkpointer),
        {"tidy": tidy_graph, "ask_expert": expert_graph},
    )


LAB = Lab(
    id="subgraphs",
    title="Subgraphs",
    group="Memory and persistence",
    summary="A graph as a node, a graph called inside a node, and who remembers what.",
    concepts=[
        "subgraph-as-node",
        "subgraph-in-node",
        "subgraph-persistence",
        "checkpoint-namespace",
        "reducer",
    ],
    build=build,
    to_input=lambda text: {"question": text},
    answer=lambda v: f"{v.get('answer', '')}\n\nLog: {', '.join(v.get('log', []))}",
    placeholder="Ask the expert something",
    options=[
        Option(
            "memory",
            "Expert remembers",
            [
                ("call", "nothing (default)"),
                ("thread", "this thread (True)"),
                ("none", "stateless (False)"),
            ],
        ),
        Option("log", "log key", [("parent", "parent only"), ("shared", "shared (duplicates)")]),
    ],
    tries=[
        Try(
            "1. Ask, no memory",
            "what   is a   checkpoint",
            "Two inner graphs run. `tidy` is a node itself, the expert is called inside a node.",
        ),
        Try(
            "2. Ask again",
            "what is a thread",
            "The expert remembers one question only. By default each call starts fresh.",
            same_thread=True,
        ),
        Try(
            "3. Ask, with memory",
            "what is a checkpoint",
            "The expert is compiled with checkpointer=True now. Go on with 4.",
            {"memory": "thread"},
        ),
        Try(
            "4. Ask again",
            "what is a thread",
            "It remembers both questions, although the parent passed only the new one.",
            {"memory": "thread"},
            same_thread=True,
        ),
        Try(
            "5. The duplicate trap",
            "what is a reducer",
            "The subgraph returns its whole `log`, and the parent adds it to its own: `received` twice.",
            {"log": "shared"},
        ),
    ],
)
