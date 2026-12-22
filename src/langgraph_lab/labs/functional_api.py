"""The same runtime without a graph: plain Python with @entrypoint and @task."""

import asyncio
import time

from langgraph.func import entrypoint, task
from langgraph.types import interrupt

from langgraph_lab.core import Built, Lab, Setup, Try, teach, work


def build(setup: Setup) -> Built:
    writer = setup.model(play_writer)

    @task
    async def look_up(angle: str) -> str:
        await work(0.8)
        # The time shows whether this ran again or came from the checkpoint.
        return f"{angle} (looked up at {time.strftime('%H:%M:%S')})"

    @task
    async def compose(topic: str, facts: list[str]) -> str:
        reply = await writer.ainvoke(f"Write one sentence about {topic}. Facts: {'; '.join(facts)}")
        return reply.text

    @entrypoint(checkpointer=setup.checkpointer)
    async def newsletter(topic: str, *, previous: list[str] | None = None):
        """Ordinary control flow. Each finished task is saved, so a resume does not repeat it."""
        published = previous or []
        # Starting tasks without waiting makes them parallel.
        facts = await asyncio.gather(*(look_up(f"{topic}: {a}") for a in ("history", "today")))
        text = await compose(topic, facts)
        teach(
            "The function reached interrupt(). On resume it starts at the top again.", "node-rerun"
        )
        decision = interrupt(
            {
                "question": "Publish this?",
                "details": {"text": text, "facts": facts},
                "actions": ["approve", "reject"],
            }
        )
        if decision["action"] != "approve":
            return entrypoint.final(value={"text": "Not published."}, save=published)
        published = [*published, topic]
        note = f"{text}\n\nPublished so far on this thread: {', '.join(published)}."
        # The caller gets `value`. The next run on this thread gets `save` as `previous`.
        return entrypoint.final(value={"text": note, "facts": facts}, save=published)

    return Built(newsletter, extra_edges=[("newsletter", "look_up"), ("newsletter", "compose")])


def play_writer(messages: list) -> str:
    topic = messages[-1].text.split("about ", 1)[1].split(". Facts")[0]
    return f"{topic.capitalize()} has a long history, and today it is everywhere."


LAB = Lab(
    id="functional-api",
    title="Functional API",
    group="Memory and persistence",
    summary="@entrypoint and @task give checkpoints and interrupts to ordinary Python code.",
    concepts=["functional-api", "task", "determinism", "interrupt", "durable-execution"],
    build=build,
    to_input=lambda text: text,
    answer=lambda values: (values or {}).get("text", "") if isinstance(values, dict) else "",
    placeholder="Name a topic",
    tries=[
        Try(
            "Write and approve",
            "coffee",
            "Approve after a few seconds. The times of the facts do not change: tasks were not repeated.",
        ),
        Try(
            "Next one on the same thread",
            "tea",
            "`previous` holds what the last run saved, so the list of published topics grows.",
            same_thread=True,
        ),
    ],
)
