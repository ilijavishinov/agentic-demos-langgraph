"""Runs a lab and reports everything that happens as a stream of events.

Three sources feed one queue:
  1. graph.astream with all stream modes: tasks, checkpoints, updates, values, tokens, custom data
  2. LangChain callbacks: what exactly went into each model and tool call, and what came out
  3. a thin layer around the store: reads and writes of long-term memory
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from langchain_core.callbacks import AsyncCallbackHandler
from langgraph.pregel import Pregel
from langgraph.store.sqlite.aio import AsyncSqliteStore
from langgraph.types import Command

from langgraph_lab.core import Built, Context, Lab, Setup, pace
from langgraph_lab.describe import channels, to_json
from langgraph_lab.models import model_factory
from langgraph_lab.narrator import Narrator

STREAM_MODES = ["tasks", "checkpoints", "updates", "values", "messages", "custom"]

_events: ContextVar[Recorder | None] = ContextVar("events", default=None)


class BadRequest(ValueError):
    """The request does not fit the thread. The message is written for the person."""


@dataclass
class Request:
    lab: Lab
    thread: str
    kind: str  # input, resume, continue, replay or fork
    text: str = ""
    answers: dict[str, Any] = field(default_factory=dict)  # interrupt id -> answer
    checkpoint: str = ""
    values: dict[str, Any] = field(default_factory=dict)
    options: dict[str, str] = field(default_factory=dict)
    provider: str = "simulated"
    user: str = "ana"
    pace: float = 1.0


class Recorder:
    """Numbers and times the events of one run."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.started = time.perf_counter()
        self.count = 0
        self.narrator: Narrator | None = None
        self.tool_of_task: dict[str, str] = {}  # Which tool a tool node task is running.
        self.open_tasks: dict[str, dict[str, Any]] = {}  # Started and not finished, by task id.

    def emit(self, type_: str, **data: Any) -> None:
        event = {"type": type_, "seq": self.count, "t": self.elapsed(), **data}
        self.count += 1
        if self.narrator and (notes := self.narrator.about(event)):
            event["notes"] = notes
        self.queue.put_nowait(event)

    def elapsed(self) -> int:
        return round((time.perf_counter() - self.started) * 1000)


class WatchedStore(AsyncSqliteStore):
    """The SQLite store, which also reports what nodes read and write."""

    async def aput(self, namespace, key, value, *args, **kwargs) -> None:
        await super().aput(namespace, key, value, *args, **kwargs)
        if recorder := _events.get():
            recorder.emit("store", op="put", namespace=list(namespace), key=key, value=dict(value))

    async def asearch(self, namespace_prefix, /, **kwargs):
        found = await super().asearch(namespace_prefix, **kwargs)
        if recorder := _events.get():
            items = [{"key": i.key, "value": i.value, "score": i.score} for i in found]
            recorder.emit(
                "store",
                op="search",
                namespace=list(namespace_prefix),
                query=kwargs.get("query"),
                found=len(found),
                items=items,
            )
        return found


class CallRecorder(AsyncCallbackHandler):
    """Records the exact input and output of model and tool calls."""

    def __init__(self, recorder: Recorder) -> None:
        self.recorder = recorder
        self.open: dict[uuid.UUID, dict[str, Any]] = {}

    @staticmethod
    def _parent(metadata: dict[str, Any] | None) -> str:
        """The task that made the call. The namespace ends in `node:task_id`."""
        return ((metadata or {}).get("langgraph_checkpoint_ns") or "").split("|")[-1].split(":")[-1]

    async def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        params = kwargs.get("invocation_params") or {}
        call = {
            "id": str(run_id),
            "parent": self._parent(metadata),
            "node": (metadata or {}).get("langgraph_node", ""),
            "model": (metadata or {}).get("ls_model_name") or params.get("_type", "model"),
            "messages": to_json(messages[0]),
            "tools": [t.get("function", t).get("name", "") for t in params.get("tools", [])],
            "schema": params.get("ls_structured", ""),
        }
        self.open[run_id] = call
        self.recorder.emit("llm_start", **call)

    async def on_llm_end(self, response, *, run_id, **kwargs):
        message = response.generations[0][0].message
        self._close_model(run_id, to_json(message), dict(message.usage_metadata or {}), "")

    async def on_llm_error(self, error, *, run_id, **kwargs):
        self._close_model(run_id, {}, {}, f"{type(error).__name__}: {error}")

    def _close_model(self, run_id, output, usage, error) -> None:
        if call := self.open.pop(run_id, None):
            self.recorder.emit(
                "llm_end",
                id=call["id"],
                parent=call["parent"],
                schema=call["schema"],
                output=output,
                usage=usage,
                error=error,
            )

    async def on_tool_start(self, serialized, input_str, *, run_id, metadata=None, **kwargs):
        call = {
            "id": str(run_id),
            "parent": self._parent(metadata),
            "name": serialized.get("name", "tool"),
        }
        self.open[run_id] = call
        self.recorder.tool_of_task[call["parent"]] = call["name"]
        self.recorder.emit("tool_start", **call, input=to_json(kwargs.get("inputs") or input_str))

    async def on_tool_end(self, output, *, run_id, **kwargs):
        if call := self.open.pop(run_id, None):
            failed = getattr(output, "status", "") == "error"
            error = output.text if failed else ""
            self.recorder.emit("tool_end", **call, output=to_json(output), error=error)

    async def on_tool_error(self, error, *, run_id, **kwargs):
        if call := self.open.pop(run_id, None):
            if type(error).__name__ in ("GraphInterrupt", "ParentCommand"):
                self.recorder.emit("tool_end", **call, output=type(error).__name__, error="")
            else:
                self.recorder.emit("tool_end", **call, output=None, error=str(error))


class Runner:
    def __init__(self, checkpointer: Any, store: Any) -> None:
        self.checkpointer = checkpointer
        self.store = store
        self._built: dict[tuple, Built] = {}
        self.busy: set[str] = set()

    def options(self, lab: Lab, given: dict[str, str]) -> dict[str, str]:
        chosen = {}
        for option in lab.options:
            allowed = [value for value, _ in option.choices]
            chosen[option.id] = given.get(option.id, allowed[0])
            if chosen[option.id] not in allowed:
                raise BadRequest(f"{option.label} has no choice {chosen[option.id]!r}.")
        return chosen

    def build(self, lab: Lab, options: dict[str, str], provider: str = "simulated") -> Built:
        key = (lab.id, provider, *sorted(options.items()))
        if key not in self._built:
            setup = Setup(
                options=options,
                checkpointer=self.checkpointer,
                store=self.store,
                model=model_factory(provider),
                live=provider != "simulated",
            )
            self._built[key] = lab.build(setup)
        return self._built[key]

    async def run(self, request: Request) -> AsyncIterator[dict[str, Any]]:
        """Yields events until the run ends. Closing the iterator stops the run."""
        if request.thread in self.busy:
            raise BadRequest("This thread is still running. Wait for it or start a new thread.")
        self.busy.add(request.thread)
        recorder = Recorder()
        task = asyncio.create_task(self._work(request, recorder))
        # Not in `finally`: when the browser leaves, this coroutine may not await any more.
        task.add_done_callback(lambda _: self.busy.discard(request.thread))
        try:
            while (event := await recorder.queue.get()) is not None:
                yield event
        finally:
            if not task.done():
                task.cancel()

    async def _work(self, request: Request, recorder: Recorder) -> None:
        try:
            await self._execute(request, recorder)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001  The page shows it, the server goes on.
            recorder.emit("end", status="error", error=_error(error), interrupts=[], answer="")
        finally:
            recorder.queue.put_nowait(None)

    async def _execute(self, request: Request, recorder: Recorder) -> None:
        lab, options = request.lab, self.options(request.lab, request.options)
        built = self.build(lab, options, request.provider)
        graph = built.graph
        pace.set(request.pace)
        _events.set(recorder)
        config: dict[str, Any] = {
            "configurable": {"thread_id": request.thread},
            "recursion_limit": lab.recursion_limit(options),
            "callbacks": [CallRecorder(recorder)],
        }
        before = await graph.aget_state({"configurable": {"thread_id": request.thread}})
        waiting, finished = await self._saved_work(request)
        names = {"": channels(graph)} | {n: channels(g) for n, g in built.subgraphs.items()}
        recorder.narrator = Narrator(names, waiting)

        given, config = await self._input(request, graph, before, config)
        known = "checkpoint_id" in before.config.get("configurable", {})
        recorder.emit("start", kind=request.kind, thread=request.thread, new_thread=not known)
        extra = {"context": Context(user_id=request.user)} if lab.uses_context else {}
        loaded = request.kind != "input"
        output: Any = None
        failure = None
        try:
            async for part in graph.astream(
                given, config, stream_mode=STREAM_MODES, subgraphs=True, version="v2", **extra
            ):
                if part["type"] == "values" and not part["ns"]:
                    output = part["data"]
                self._report(part, built, recorder, loaded, finished)
        except Exception as error:  # noqa: BLE001  Any lab may fail in any way.
            failure = _error(error)

        after = await graph.aget_state({"configurable": {"thread_id": request.thread}})
        interrupts = [present(i) for i in after.interrupts]
        status = "error" if failure else "waiting" if interrupts else "done"
        values = after.values if isinstance(after.values, dict) else {}
        merged = {**values, **output} if isinstance(output, dict) else values
        answer = lab.answer(merged) if status == "done" else ""
        recorder.emit(
            "end",
            status=status,
            error=failure,
            interrupts=interrupts,
            answer=answer,
            can_continue=bool(after.next),
        )

    async def _saved_work(self, request: Request) -> tuple[set[str], set[str]]:
        """Tasks of the open super-step: those that stopped halfway, and those with a result."""
        if request.kind not in ("resume", "continue"):
            return set(), set()
        config = {"configurable": {"thread_id": request.thread, "checkpoint_ns": ""}}
        saved = await self.checkpointer.aget_tuple(config)
        halfway = {"__error__", "__interrupt__", "__resume__", "__scheduled__"}
        writes = saved.pending_writes or [] if saved else []
        finished = {task for task, channel, _ in writes if channel not in halfway}
        return {task for task, _, _ in writes} - finished, finished

    async def _input(self, request, graph: Pregel, before, config) -> tuple[Any, dict[str, Any]]:
        match request.kind:
            case "input":
                return request.lab.to_input(request.text), config
            case "resume":
                waiting = {i.id: i for i in before.interrupts}
                if not request.answers or not set(request.answers) <= set(waiting):
                    raise BadRequest("Nothing is waiting for this answer on this thread.")
                answers = {i: answer_for(waiting[i], a) for i, a in request.answers.items()}
                return Command(resume=answers), config
            case "continue":
                if not before.next:
                    raise BadRequest("This thread has no unfinished work.")
                return None, config
        config["configurable"]["checkpoint_id"] = request.checkpoint
        if request.kind == "fork":
            target = {"configurable": {**config["configurable"], "checkpoint_ns": ""}}
            forked = await graph.aupdate_state(target, request.values)
            config["configurable"] = dict(forked["configurable"])
        return None, config

    def _report(
        self,
        part: dict[str, Any],
        built: Built,
        recorder: Recorder,
        loaded: bool,
        finished: set[str],
    ) -> None:
        """One stream part becomes one event for the panel, plus its raw form for the Stream tab."""
        mode, ns, data = part["type"], list(part["ns"]), part["data"]
        if mode == "messages":
            chunk, metadata = data
            if chunk.type == "AIMessageChunk" and chunk.text:
                node = metadata.get("langgraph_node", "")
                recorder.emit("token", ns=ns, node=node, text=chunk.text, mode=mode)
            return
        raw = {"mode": mode, "ns": ns}
        graph_name = ""
        if ns:
            node, _, task = ns[-1].partition(":")
            # An agent that a tool calls runs inside the tool node. Name it after the tool.
            graph_name = node if node in built.subgraphs else recorder.tool_of_task.get(task, node)
        if mode == "tasks" and "triggers" in data:
            nested = ""
            if not ns and data["name"] in built.subgraphs:
                nested = "node" if _is_graph_node(built, data["name"]) else "call"
            task = {**raw, "id": data["id"], "name": data["name"], "graph": graph_name}
            recorder.open_tasks[data["id"]] = task
            recorder.emit(
                "task_start",
                **task,
                input=to_json(data["input"]),
                triggers=[str(t) for t in data["triggers"]],
                has_subgraph=nested,
                is_task=not ns and data["name"] not in built.graph.nodes,
                reused=data["id"] in finished,
            )
        elif mode == "tasks":
            recorder.open_tasks.pop(data["id"], None)
            result = (
                data["result"] if isinstance(data["result"], dict) else {"result": data["result"]}
            )
            recorder.emit(
                "task_end",
                **raw,
                id=data["id"],
                name=data["name"],
                graph=graph_name,
                result=to_json(result),
                writes=[k for k in result if not k.startswith("__")],
                error=str(data["error"]) if data["error"] else "",
                interrupts=to_json(data["interrupts"]),
            )
        elif mode == "checkpoints":
            settings = data["config"]["configurable"]
            recorder.emit(
                "checkpoint",
                **raw,
                id=settings["checkpoint_id"],
                step=data["metadata"].get("step"),
                source=data["metadata"].get("source"),
                next=list(data["next"]),
                values=to_json(data["values"]),
                loaded=loaded,
            )
        elif mode == "custom":
            recorder.emit("custom", **raw, data=to_json(data))
        else:
            recorder.emit(mode, **raw, data=to_json(data))
            if mode == "updates" and (data.get("__metadata__") or {}).get("cached"):
                self._close_cached(data, ns, recorder)

    @staticmethod
    def _close_cached(data: dict[str, Any], ns: list[str], recorder: Recorder) -> None:
        """LangGraph reports no end for a task whose result came from the node cache."""
        for name, result in data.items():
            for task in list(recorder.open_tasks.values()):
                if task["name"] == name and task["ns"] == ns:
                    del recorder.open_tasks[task["id"]]
                    result = result if isinstance(result, dict) else {"result": result}
                    recorder.emit(
                        "task_end",
                        **task,
                        result=to_json(result),
                        writes=[k for k in result if not k.startswith("__")],
                        error="",
                        interrupts=[],
                        cached=True,
                    )
                    break


def _is_graph_node(built: Built, name: str) -> bool:
    """True if the compiled graph itself is the node, False if a node or tool calls it."""
    node = built.graph.nodes.get(name)
    return node is not None and node.bound is built.subgraphs[name]


def _error(error: Exception) -> dict[str, str]:
    return {
        "type": type(error).__name__,
        "text": str(error).split("\nFor troubleshooting")[0][:600],
    }


def present(interrupt: Any) -> dict[str, Any]:
    """An interrupt as a form for the page. HumanInTheLoopMiddleware has its own payload."""
    value = interrupt.value
    if isinstance(value, dict) and "action_requests" in value:
        action = value["action_requests"][0]
        value = {
            "question": f"Run {action['name']}?",
            "details": {},
            "actions": ["approve", "edit", "reject"],
            "editable": action["args"],
        }
    if not isinstance(value, dict):
        value = {"question": str(value)}
    return {"id": interrupt.id, "actions": ["approve", "reject"], **to_json(value)}


def answer_for(interrupt: Any, answer: Any) -> Any:
    """The page's answer in the form that the waiting code expects."""
    if not isinstance(answer, dict) or answer.get("action") not in ("approve", "edit", "reject"):
        raise BadRequest("The answer needs an action: approve, edit or reject.")
    value = interrupt.value
    if not (isinstance(value, dict) and "action_requests" in value):
        return answer
    decisions = []
    for request in value["action_requests"]:
        if answer["action"] == "edit":
            args = {k: answer.get(k, v) for k, v in request["args"].items()}
            edited = {"name": request["name"], "args": args}
            decisions.append({"type": "edit", "edited_action": edited})
        elif answer["action"] == "reject":
            decisions.append({"type": "reject", "message": "The person said no. Do not try again."})
        else:
            decisions.append({"type": "approve"})
    return {"decisions": decisions}
