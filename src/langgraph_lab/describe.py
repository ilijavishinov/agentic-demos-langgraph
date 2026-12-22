"""Turns graphs and Python values into JSON for the page."""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Mapping
from typing import Any

from langchain_core.messages import BaseMessage
from langgraph.channels import BinaryOperatorAggregate
from langgraph.pregel import Pregel
from langgraph.types import Command, Interrupt, Overwrite, Send
from pydantic import BaseModel

from langgraph_lab.core import Built, Lab


def to_json(value: Any) -> Any:
    """A readable JSON form. Unknown objects become their repr, so this never fails a run."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, BaseMessage):
        shown = {"message": value.type, "text": value.text, "id": value.id}
        for name in ("tool_calls", "tool_call_id", "name", "status"):
            if found := getattr(value, name, None):
                shown[name] = to_json(found)
        return shown
    if isinstance(value, Overwrite):
        return {"Overwrite": to_json(value.value)}
    if isinstance(value, Send):
        return {"Send": value.node, "input": to_json(value.arg)}
    if isinstance(value, Command):
        fields = {name: getattr(value, name) for name in ("goto", "update", "resume", "graph")}
        return {"Command": {k: to_json(v) for k, v in fields.items() if v not in (None, (), [])}}
    if isinstance(value, Interrupt):
        return {"Interrupt": to_json(value.value), "id": value.id}
    if isinstance(value, BaseModel):
        return to_json(value.model_dump())
    if isinstance(value, Mapping):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [to_json(v) for v in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_json(getattr(value, f.name)) for f in dataclasses.fields(value)}
    return repr(value)[:500]


def channels(graph: Pregel) -> dict[str, dict[str, str]]:
    """The keys of the state and how each one merges updates."""
    found = {}
    for name, channel in graph.channels.items():
        if name.startswith("__") or ":" in name or name in graph.nodes:
            continue
        if isinstance(channel, BinaryOperatorAggregate):
            reducer = getattr(channel.operator, "__name__", "custom")
            reducer = {"_add_messages": "add_messages"}.get(reducer, reducer)
            found[name] = {"kind": "reducer", "reducer": reducer}
        else:
            found[name] = {"kind": "last value", "reducer": ""}
    return found


def drawing(graph: Pregel, extra_edges: list[tuple[str, str]] = ()) -> dict[str, Any]:
    drawn = graph.get_graph()
    nodes = list(dict.fromkeys(drawn.nodes))
    edges = [
        {"from": e.source, "to": e.target, "conditional": bool(e.conditional)} for e in drawn.edges
    ]
    for source, target in extra_edges:
        nodes += [n for n in (source, target) if n not in nodes]
        if not any(e["from"] == source and e["to"] == target for e in edges):
            edges.append({"from": source, "to": target, "conditional": True})
    return {"nodes": nodes, "edges": edges, "channels": channels(graph)}


def lab_card(lab: Lab) -> dict[str, Any]:
    return {
        "id": lab.id,
        "title": lab.title,
        "group": lab.group,
        "summary": lab.summary,
        "concepts": list(lab.concepts),
        "placeholder": lab.placeholder,
        "options": [dataclasses.asdict(option) for option in lab.options],
        "tries": [dataclasses.asdict(t) for t in lab.tries],
        "usesUser": lab.uses_context,
        "file": f"src/langgraph_lab/labs/{lab.build.__module__.rsplit('.', 1)[-1]}.py",
        "source": inspect.getsource(inspect.getmodule(lab.build)),
    }


def lab_graphs(built: Built) -> dict[str, Any]:
    return {
        "root": drawing(built.graph, built.extra_edges),
        "subgraphs": {name: drawing(graph) for name, graph in built.subgraphs.items()},
    }
