"""The web server: a small JSON API, one streaming endpoint, and the static page.

It is made for one person on their own machine. It has no login, so it listens on 127.0.0.1 only.
"""

from __future__ import annotations

import contextlib
import json
import re
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.errors import InvalidUpdateError
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request as HttpRequest
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from langgraph_lab import library
from langgraph_lab.core import Lab
from langgraph_lab.describe import lab_card, lab_graphs, to_json
from langgraph_lab.labs import LABS
from langgraph_lab.models import available_providers
from langgraph_lab.runner import BadRequest, Request, Runner, WatchedStore, present
from langgraph_lab.traces import Traces

WEB = Path(__file__).parent / "web"
NOTES = Path(__file__).parents[2] / "docs" / "notes"
USERS = ["ana", "marko"]
KINDS = {"input", "resume", "continue", "replay", "fork"}


def create_app(data: Path) -> Starlette:
    data.mkdir(parents=True, exist_ok=True)

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        index = {"dims": library.DIMENSIONS, "embed": library.embed, "fields": ["text"]}
        async with (
            AsyncSqliteSaver.from_conn_string(str(data / "checkpoints.sqlite")) as checkpointer,
            WatchedStore.from_conn_string(str(data / "store.sqlite"), index=index) as store,
        ):
            await checkpointer.setup()
            await store.setup()
            app.state.runner = Runner(checkpointer, store)
            app.state.store = store
            app.state.checkpointer = checkpointer
            app.state.traces = Traces(data / "traces.sqlite")
            yield
            app.state.traces.close()

    return Starlette(
        lifespan=lifespan,
        # Refuses other host names, so that a web page cannot reach this server by DNS tricks.
        middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])],
        exception_handlers={BadRequest: _bad_request, HTTPException: _http_error},
        routes=[
            Route("/", lambda request: FileResponse(WEB / "index.html")),
            Route("/api/content", content),
            Route("/api/labs/{lab}/graph", graph),
            Route("/api/labs/{lab}/threads", threads),
            Route("/api/threads/{thread}", thread, methods=["GET"]),
            Route("/api/threads/{thread}", delete_thread, methods=["DELETE"]),
            Route("/api/run", run, methods=["POST"]),
            Route("/api/memories", memories, methods=["GET"]),
            Route("/api/memories/delete", delete_memory, methods=["POST"]),
            Mount("/", StaticFiles(directory=WEB)),
        ],
    )


async def _bad_request(request: HttpRequest, error: Exception) -> JSONResponse:
    return JSONResponse({"error": str(error)}, 400)


async def _http_error(request: HttpRequest, error: HTTPException) -> JSONResponse:
    return JSONResponse({"error": error.detail}, error.status_code)


def _lab(request: HttpRequest) -> Lab:
    if found := LABS.get(request.path_params["lab"]):
        return found
    raise HTTPException(404, "There is no such lab.")


async def _body(request: HttpRequest) -> dict[str, Any]:
    # A form on another site can post text, but not JSON. This check keeps such requests out.
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Send JSON.")
    try:
        body = await request.json()
    except json.JSONDecodeError:
        raise HTTPException(400, "This is not valid JSON.") from None
    if not isinstance(body, dict):
        raise HTTPException(400, "Send a JSON object.")
    return body


async def content(request: HttpRequest) -> JSONResponse:
    """Everything that does not change while the server runs."""
    notes = {path.stem: path.read_text() for path in sorted(NOTES.glob("*.md"))}
    return JSONResponse(
        {
            "labs": [lab_card(lab) for lab in LABS.values()],
            "concepts": list(library.concepts().values()),
            "notes": notes,
            "providers": available_providers(),
            "users": USERS,
        }
    )


async def graph(request: HttpRequest) -> JSONResponse:
    lab, runner = _lab(request), request.app.state.runner
    options = runner.options(lab, dict(request.query_params))
    return JSONResponse(lab_graphs(runner.build(lab, options)))


async def threads(request: HttpRequest) -> JSONResponse:
    return JSONResponse(request.app.state.traces.threads(_lab(request).id))


async def run(request: HttpRequest) -> StreamingResponse:
    """Runs a lab. Answers with one JSON object per line, as things happen."""
    body = await _body(request)
    lab = LABS.get(str(body.get("lab")))
    if lab is None:
        raise BadRequest("There is no such lab.")
    thread_id = str(body.get("thread") or uuid.uuid4().hex)
    if not re.fullmatch(r"[0-9a-f]{32}", thread_id):
        raise BadRequest("This is not a thread id.")
    kind, text = str(body.get("kind", "input")), str(body.get("text", "")).strip()
    if kind not in KINDS:
        raise BadRequest(f"Unknown kind of run: {kind}")
    if kind == "input" and not text:
        raise BadRequest("Write something first.")
    if len(text) > 4000:
        raise BadRequest("This is too long. The limit is 4000 characters.")
    traces: Traces = request.app.state.traces
    if (last := traces.last_request(thread_id)) and last[0] != lab.id:
        raise BadRequest("This thread belongs to another lab.")
    if kind in ("replay", "fork") and not body.get("checkpoint"):
        raise BadRequest("Choose a checkpoint.")
    provider = str(body.get("provider", "simulated"))
    if provider not in {p["id"] for p in available_providers()}:
        raise BadRequest("This model is not available here.")
    user = str(body.get("user", USERS[0]))
    if user not in USERS:
        raise BadRequest("There is no such user.")
    runner: Runner = request.app.state.runner
    job = Request(
        lab=lab,
        thread=thread_id,
        kind=kind,
        text=text,
        answers=dict(body.get("answers") or {}),
        checkpoint=str(body.get("checkpoint", "")),
        values=dict(body.get("values") or {}),
        options=runner.options(lab, dict(body.get("options") or {})),
        provider=provider,
        user=user,
        pace=min(max(float(body.get("pace", 1)), 0), 4),
    )
    kept = {
        "kind": kind,
        "text": text,
        "answers": job.answers,
        "options": job.options,
        "provider": provider,
        "user": user,
    }

    async def lines() -> AsyncIterator[str]:
        events: list[dict[str, Any]] = []
        try:
            async for event in runner.run(job):
                events.append(event)
                yield json.dumps(event) + "\n"
        finally:
            if events and events[-1]["type"] != "end":  # The person pressed Stop or left.
                events.append(_stopped(events[-1]))
            if events:
                traces.save(thread_id, lab.id, kept, events)

    # Starting here turns "this thread is still running" into a proper error response.
    if thread_id in runner.busy:
        raise BadRequest("This thread is still running. Wait for it or start a new thread.")
    return StreamingResponse(
        lines(), media_type="application/x-ndjson", headers={"X-Thread": thread_id}
    )


def _stopped(last: dict[str, Any]) -> dict[str, Any]:
    text = "You stopped the run. Continue goes on from the last checkpoint."
    return {
        "type": "end",
        "seq": last["seq"] + 1,
        "t": last["t"],
        "status": "stopped",
        "error": None,
        "interrupts": [],
        "answer": "",
        "can_continue": True,
        "notes": [{"text": text, "concept": "durable-execution", "tone": "warn"}],
    }


async def thread(request: HttpRequest) -> JSONResponse:
    """The runs of a thread, its current state, and all checkpoints."""
    thread_id, traces = request.path_params["thread"], request.app.state.traces
    if (last := traces.last_request(thread_id)) is None:
        raise HTTPException(404, "There is no such thread.")
    lab, runner = LABS[last[0]], request.app.state.runner
    built = runner.build(lab, runner.options(lab, last[1]["options"]))
    config = {"configurable": {"thread_id": thread_id}}
    history = [
        {
            "id": s.config["configurable"]["checkpoint_id"],
            "parent": (s.parent_config or {}).get("configurable", {}).get("checkpoint_id"),
            "step": s.metadata.get("step"),
            "source": s.metadata.get("source"),
            "next": list(s.next),
            "values": to_json(s.values),
            "created": s.created_at,
            "interrupted": any(t.interrupts for t in s.tasks),
            "error": next((str(t.error) for t in s.tasks if t.error), ""),
        }
        async for s in built.graph.aget_state_history(config, limit=100)
    ]
    try:
        now = await built.graph.aget_state(config)
        values, following, interrupts = to_json(now.values), list(now.next), now.interrupts
    except InvalidUpdateError:
        # The saved writes of the open step contradict each other. Show the last good checkpoint.
        values, following, interrupts = history[0]["values"], history[0]["next"], ()
    inner: dict[str, int] = {}
    async for saved in request.app.state.checkpointer.alist(config, limit=500):
        name = saved.config["configurable"].get("checkpoint_ns", "")
        inner[name] = inner.get(name, 0) + 1
    return JSONResponse(
        {
            "lab": lab.id,
            "runs": traces.runs(thread_id) if request.query_params.get("runs") else [],
            "values": values,
            "next": following,
            "interrupts": [present(i) for i in interrupts],
            "checkpoints": history,
            "namespaces": inner,
        }
    )


async def delete_thread(request: HttpRequest) -> JSONResponse:
    thread_id = request.path_params["thread"]
    await request.app.state.checkpointer.adelete_thread(thread_id)
    request.app.state.traces.delete(thread_id)
    return JSONResponse({"deleted": thread_id})


async def memories(request: HttpRequest) -> JSONResponse:
    """Everything in the store, for all users of this lab."""
    found = await request.app.state.store.asearch((), limit=200)
    return JSONResponse(
        [
            {
                "namespace": list(i.namespace),
                "key": i.key,
                "value": i.value,
                "updated": str(i.updated_at),
            }
            for i in found
        ]
    )


async def delete_memory(request: HttpRequest) -> JSONResponse:
    body = await _body(request)
    namespace = tuple(str(part) for part in body.get("namespace") or ())
    if not namespace or not body.get("key"):
        raise BadRequest("Name the namespace and the key.")
    await request.app.state.store.adelete(namespace, str(body["key"]))
    return JSONResponse({"deleted": body["key"]})
