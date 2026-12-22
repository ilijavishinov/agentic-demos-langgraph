"""A short chain with checkpoints to go back to, run again, or change."""

import random
from typing import NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from langgraph_lab.core import Built, Lab, Setup, Try, work

TOPICS = [
    "socks in the dryer",
    "a cat on a keyboard",
    "a meeting about meetings",
    "a lost umbrella",
]


class State(TypedDict):
    audience: str
    topic: NotRequired[str]
    outline: NotRequired[str]
    joke: NotRequired[str]


def build(setup: Setup) -> Built:
    writer = setup.model(play_writer)

    async def pick_topic(state: State) -> dict:
        await work(0.6)
        return {"topic": random.choice(TOPICS)}  # Random on purpose: a replay may differ.

    async def outline(state: State) -> dict:
        reply = await writer.ainvoke(
            f"OUTLINE a joke about {state['topic']} for {state['audience']}"
        )
        return {"outline": reply.text}

    async def write(state: State) -> dict:
        reply = await writer.ainvoke(
            f"WRITE a two-line joke about {state['topic']}\nOutline: {state['outline']}"
        )
        return {"joke": reply.text}

    graph = StateGraph(State)
    graph.add_sequence([pick_topic, outline, write])
    graph.add_edge(START, "pick_topic")
    graph.add_edge("write", END)
    return Built(graph.compile(checkpointer=setup.checkpointer))


def play_writer(messages: list) -> str:
    prompt = messages[-1].text
    topic = prompt.split(" about ", 1)[1].split("\n")[0].split(" for ")[0]
    if prompt.startswith("OUTLINE"):
        return f"Setup: everybody knows {topic}. Twist: it was planned all along."
    return f"Why does nobody talk about {topic}?\nBecause it already booked a follow-up."


LAB = Lab(
    id="time-travel",
    title="Time travel",
    group="Memory and persistence",
    summary="Each super-step leaves a checkpoint. Go back to one, replay it, or fork with new values.",
    concepts=["checkpoint", "replay", "fork", "state-history", "as-node", "durability"],
    build=build,
    to_input=lambda text: {"audience": text},
    answer=lambda values: values.get("joke", ""),
    placeholder="Who is the joke for?",
    tries=[
        Try(
            "1. Run it once",
            "software developers",
            "Five checkpoints appear in Checkpoints, one for each super-step boundary.",
        ),
        Try(
            "2. Replay",
            "",
            "In Checkpoints, press Replay where next is `outline`. `pick_topic` does not run again.",
        ),
        Try(
            "3. Fork",
            "",
            "Press Fork on the same checkpoint, change `topic`, and run. The old history stays.",
        ),
    ],
)
