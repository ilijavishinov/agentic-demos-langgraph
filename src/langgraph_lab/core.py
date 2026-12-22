"""What a lab is, and the small helpers that all labs share."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.pregel import Pregel

# How long simulated work takes, relative to normal. The page sets it for each run.
pace: ContextVar[float] = ContextVar("pace", default=1.0)


@dataclass
class Context:
    """Runtime context: facts about this run that nodes may read but that are not state."""

    user_id: str = "ana"


@dataclass
class Option:
    """A switch in the page that changes how the graph is built."""

    id: str
    label: str
    choices: list[tuple[str, str]]  # (value, label); the first one is the default


@dataclass
class Try:
    """A guided experiment: one click sends `text` with `options`.

    It starts a new thread, unless `same_thread` says that it continues the last one.
    """

    label: str
    text: str
    watch: str
    options: dict[str, str] = field(default_factory=dict)
    same_thread: bool = False


@dataclass
class Setup:
    """What a lab gets when its graph is built."""

    options: dict[str, str]
    checkpointer: Any
    store: Any
    # model(brain, small=False) returns a chat model. `brain` is the rule-based stand-in for the
    # simulated mode, `small` asks for a cheaper model.
    model: Callable[..., Any]
    live: bool = False


@dataclass
class Built:
    graph: Pregel
    # Graphs that run inside a node or a tool. The map draws each one in its own frame.
    subgraphs: dict[str, Pregel] = field(default_factory=dict)
    # Jumps that LangGraph cannot see when it draws the graph, such as those of an error handler.
    extra_edges: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Lab:
    id: str
    title: str
    group: str
    summary: str
    concepts: Sequence[str]
    build: Callable[[Setup], Built]
    to_input: Callable[[str], Any]
    answer: Callable[[Any], str]
    placeholder: str
    tries: list[Try]
    options: list[Option] = field(default_factory=list)
    uses_context: bool = False
    recursion_limit: Callable[[dict[str, str]], int] = lambda options: 60


async def work(seconds: float) -> None:
    """Stands for slow work such as a request, so that a person can follow the map."""
    await asyncio.sleep(seconds * pace.get())


def teach(text: str, concept: str | None = None) -> None:
    """Adds a line to the Steps tab from inside a node, through the `custom` stream mode."""
    get_stream_writer()({"teach": text, "concept": concept})
