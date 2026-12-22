"""Explains each event in one plain sentence and links it to a concept.

The narrator only reads events. What it says is therefore what really happened, not a script.
"""

from __future__ import annotations

from typing import Any

Note = dict[str, Any]


def note(text: str, concept: str | None = None, tone: str = "") -> Note:
    return {"text": text, "concept": concept, "tone": tone}


def _names(items: list[str]) -> str:
    counted = dict.fromkeys(items)
    shown = [f"`{n}`" + (f" x{items.count(n)}" if items.count(n) > 1 else "") for n in counted]
    return ", ".join(shown)


class Narrator:
    def __init__(self, channels: dict[str, dict[str, dict[str, str]]], waiting: set[str]) -> None:
        self.channels = channels  # State keys by graph; "" is the root.
        self.waiting = waiting  # Tasks that an interrupt or a failure left unfinished.
        self.first_checkpoint = True

    def about(self, event: dict[str, Any]) -> list[Note]:
        handler = getattr(self, f"_{event['type']}", None)
        return handler(event) if handler else []

    def _start(self, e: dict[str, Any]) -> list[Note]:
        thread = f"thread `{e['thread'][:8]}`"
        match e["kind"]:
            case "input" if e["new_thread"]:
                text = f"New input on a new {thread}. The state starts empty."
            case "input":
                text = f"New input on {thread}. It is merged into the state that is already there."
            case "resume":
                text = (
                    f"Command(resume=...) brings your answer to the waiting interrupt on {thread}."
                )
                return [note(text, "command-resume")]
            case "continue":
                text = f"invoke(None) continues {thread} from its last checkpoint."
                return [note(text, "durable-execution")]
            case "replay":
                text = "Replay: earlier nodes are skipped, later nodes really run again."
                return [note(text, "replay")]
            case _:
                text = "update_state wrote a new checkpoint. The run goes on from this fork."
                return [note(text, "fork")]
        return [note(text, "thread")]

    def _checkpoint(self, e: dict[str, Any]) -> list[Note]:
        if e["ns"]:
            return []
        loaded, self.first_checkpoint = self.first_checkpoint and e["loaded"], False
        upcoming = [n for n in e["next"] if n != "__start__"]
        if loaded:
            return [note(f"Loaded checkpoint {e['step']}. Next: {_names(upcoming)}.", "checkpoint")]
        if e["source"] == "input":
            return []
        found = [
            note(
                f"Checkpoint {e['step']} saved. Next: {_names(upcoming) or 'nothing, the graph is done'}.",
                "checkpoint",
            )
        ]
        if len(upcoming) > 1:
            text = (
                f"The next super-step runs {len(upcoming)} tasks in parallel: {_names(upcoming)}."
            )
            found.append(note(text, "parallel"))
        return found

    def _task_start(self, e: dict[str, Any]) -> list[Note]:
        name, where = f"`{e['name']}`", self._where(e)
        if e["reused"]:
            text = f"{name} finished before. Its saved result is used, it does not run again."
            return [note(text, "task" if e["is_task"] else "pending-writes", "good")]
        if e["id"] in self.waiting:
            text = f"{name} starts again from its first line{where}."
            return [note(text, "node-rerun", "warn")]
        if e["is_task"]:
            return [note(f"@task {name} starts. Its result will be saved.", "task")]
        if "__pregel_push" in e["triggers"] and not e["ns"]:
            return [note(f"{name} starts through Send, with its own input.", "send")]
        if e["has_subgraph"]:
            concept = "subgraph-as-node" if e["has_subgraph"] == "node" else "subgraph-in-node"
            return [note(f"{name} starts. There is a graph inside it.", concept)]
        return [note(f"{name} starts{where}.", "node")]

    def _task_end(self, e: dict[str, Any]) -> list[Note]:
        name = f"`{e['name']}`"
        if e["error"]:
            return [note(f"{name} failed: {e['error']}", "retry", "bad")]
        if e["name"].startswith("__error_handler__"):
            text = f"All attempts failed, so the error handler of `{e['name'][17:]}` takes over."
            return [note(text, "error-handler", "warn")]
        if e["interrupts"]:
            text = f"interrupt() paused {name}. The state is saved and nothing has to keep running."
            return [note(text, "interrupt", "warn")]
        if e.get("cached"):
            text = f"{name} did not run. The node cache already had the result for this input."
            return [note(text, "node-cache", "good")]
        channels = self.channels.get(e["graph"], {})
        appended = [k for k in e["writes"] if channels.get(k, {}).get("kind") == "reducer"]
        replaced = [k for k in e["writes"] if k not in appended]
        parts = [f"`{k}` through its reducer `{channels[k]['reducer']}`" for k in appended]
        parts += [f"`{k}`" for k in replaced]
        text = f"{name} is done" + (f" and writes {', '.join(parts)}." if parts else ".")
        return [note(text, "reducer" if appended else "state")]

    def _llm_end(self, e: dict[str, Any]) -> list[Note]:
        if e["error"]:
            return [note(f"The model call failed: {e['error']}", None, "bad")]
        tokens = f"{e['usage'].get('input_tokens', 0)} tokens in, {e['usage'].get('output_tokens', 0)} out"
        if calls := [c["name"] for c in e["output"].get("tool_calls", [])]:
            return [note(f"The model asks for {_names(calls)} ({tokens}).", "tool-calling")]
        if e["schema"]:
            return [
                note(f"The model fills the schema `{e['schema']}` ({tokens}).", "structured-output")
            ]
        return [note(f"The model answers with text ({tokens}).", "streaming")]

    def _tool_end(self, e: dict[str, Any]) -> list[Note]:
        if e["error"]:
            text = f"Tool `{e['name']}` failed: {e['error']}"
            return [note(text, "tool-error", "bad")]
        return [note(f"Tool `{e['name']}` returned a result.", "tool-node")]

    def _store(self, e: dict[str, Any]) -> list[Note]:
        place = " / ".join(e["namespace"])
        if e["op"] == "put":
            text = f"Long-term memory: saved `{e['key']}` under {place}."
        else:
            text = f"Long-term memory: searched {place}, found {e['found']}."
        return [note(text, "long-term-memory")]

    def _custom(self, e: dict[str, Any]) -> list[Note]:
        if isinstance(e["data"], dict) and "teach" in e["data"]:
            return [note(e["data"]["teach"], e["data"].get("concept"), "teach")]
        return []

    def _end(self, e: dict[str, Any]) -> list[Note]:
        match e["status"]:
            case "waiting":
                count = len(e["interrupts"])
                what = "1 interrupt waits" if count == 1 else f"{count} interrupts wait"
                return [note(f"The run ends here. {what} for you.", "interrupt", "warn")]
            case "error":
                concept = {
                    "InvalidUpdateError": "reducer",
                    "GraphRecursionError": "recursion-limit",
                }.get(e["error"]["type"], "durable-execution")
                return [note(f"The run failed: {e['error']['type']}.", concept, "bad")]
            case "stopped":
                return [
                    note(
                        "You stopped the run. Continue goes on from the last checkpoint.",
                        "durable-execution",
                        "warn",
                    )
                ]
        return [note(f"Finished in {e['t'] / 1000:.1f} s.", None, "good")]

    @staticmethod
    def _where(e: dict[str, Any]) -> str:
        return f" inside `{e['graph']}`" if e["ns"] else ""
