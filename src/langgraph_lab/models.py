"""The chat models: a simulated one, the Claude API, and Claude through a local Claude Code.

A lab asks for a model with `setup.model(brain)`. `brain` is a plain function that plays the model
in the simulated mode, so every experiment gives the same result each time and costs nothing. In the
live modes `brain` is ignored and Claude answers. The graph around the model is the same in all modes.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import tempfile
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.tool import tool_call_chunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel

from langgraph_lab.core import pace

MODEL = os.environ.get("LANGGRAPH_LAB_MODEL", "claude-opus-5-6")
SMALL_MODEL = os.environ.get("LANGGRAPH_LAB_SMALL_MODEL", "claude-haiku-5-5")
EFFORT = os.environ.get("LANGGRAPH_LAB_EFFORT", "medium")


def has_api_credentials() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    # Written by `ant auth login`.
    return any((Path.home() / ".config" / "anthropic").glob("credentials/*"))


def available_providers() -> list[dict[str, str]]:
    providers = [{"id": "simulated", "label": "Simulated model", "detail": "free, repeatable"}]
    if has_api_credentials():
        providers.append({"id": "anthropic", "label": MODEL, "detail": "Claude API"})
    if shutil.which("claude"):
        providers.append({"id": "claude-code", "label": MODEL, "detail": "Claude Code login"})
    return providers


def model_factory(provider: str) -> Callable[..., BaseChatModel]:
    """A function (brain, small=False) -> model. `small` asks for the cheaper model."""
    if provider == "simulated":
        return lambda brain, small=False: SimulatedModel(brain=brain)
    if provider == "anthropic":
        return lambda brain, small=False: _claude_api(SMALL_MODEL if small else MODEL)
    if provider == "claude-code":
        return lambda brain, small=False: ClaudeCodeModel(model=SMALL_MODEL if small else MODEL)
    raise ValueError(f"Unknown model provider: {provider}")


def structured(model: BaseChatModel, schema: type[BaseModel]) -> Runnable[Any, Any]:
    """The model, made to answer with an instance of `schema`."""
    if isinstance(model, SimulatedModel | ClaudeCodeModel):
        return model.with_structured_output(schema)
    # Current Claude models refuse a forced tool call, so ask for JSON that follows a schema.
    return model.with_structured_output(schema, method="json_schema")


def _claude_api(name: str) -> BaseChatModel:
    from langchain_anthropic import ChatAnthropic

    extra: dict[str, Any] = {"cache_control": {"type": "ephemeral"}}
    betas: list[str] = []
    if "haiku" not in name:
        # Another Claude model answers when a safety check declines a harmless request.
        extra["fallbacks"] = "default"
        betas = ["server-side-fallback-2026-07-01"]
    return ChatAnthropic(
        model_name=name,
        max_tokens_to_sample=16_000,
        timeout=300,
        stop=None,
        thinking={"type": "adaptive"},
        effort=EFFORT,
        streaming=True,
        betas=betas,
        model_kwargs=extra,
    )


class SimulatedModel(BaseChatModel):
    """Plays a chat model with a function. It streams tokens and can call tools like a real one."""

    brain: Callable[..., Any]

    @property
    def _llm_type(self) -> str:
        return "simulated"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Runnable[Any, Any]:
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return self.bind(ls_structured=schema.__name__) | RunnableLambda(
            lambda message: schema.model_validate_json(message.text), name="parse"
        )

    def _think(self, messages: list[BaseMessage]) -> AIMessage:
        reply = self.brain(messages)
        if isinstance(reply, AIMessage):
            message = reply
        else:
            message = AIMessage(reply.model_dump_json() if isinstance(reply, BaseModel) else reply)
        read = sum(len(m.text) + len(str(getattr(m, "tool_calls", ""))) for m in messages) // 4
        written = max(1, (len(message.text) + len(str(message.tool_calls))) // 4)
        message.usage_metadata = {
            "input_tokens": read,
            "output_tokens": written,
            "total_tokens": read + written,
        }
        return message

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._think(messages))])

    async def _astream(
        self, messages, stop=None, run_manager=None, **kwargs
    ) -> AsyncIterator[ChatGenerationChunk]:
        message = self._think(messages)
        await asyncio.sleep(0.35 * pace.get())
        for piece in re.findall(r"\S+\s*|\s+", message.text):
            chunk = ChatGenerationChunk(message=AIMessageChunk(piece))
            if run_manager:
                await run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk
            await asyncio.sleep(0.018 * pace.get())
        calls = [
            tool_call_chunk(name=c["name"], args=json.dumps(c["args"]), id=c["id"], index=i)
            for i, c in enumerate(message.tool_calls)
        ]
        yield ChatGenerationChunk(
            message=AIMessageChunk(
                "", tool_call_chunks=calls, usage_metadata=message.usage_metadata
            )
        )


def call(tool: str, /, **args: Any) -> dict[str, Any]:
    """A tool call, as the simulated brains return it."""
    return {"name": tool, "args": args, "id": f"call_{uuid.uuid4().hex[:10]}"}


_PROTOCOL = """

# How to reply
The message below is a transcript of the conversation so far. Write only the next assistant turn.
Reply with `text` and `tool_calls`. To use tools, list them in `tool_calls`, several at once when \
they do not depend on each other; the results appear in the next transcript. `arguments` is a JSON \
object written as a string. When you need no tool, leave `tool_calls` empty and put the full \
answer in `text`.

# Tools
{tools}"""


class ClaudeCodeError(RuntimeError):
    """The command line did not give a usable reply."""


class ClaudeCodeModel(BaseChatModel):
    """Sends each request through the `claude` command line, which uses the login of this machine.

    Claude Code is an agent, but here it acts as a plain model: its own tools, settings and MCP
    servers are off. The reply arrives in one piece, so this mode shows no token streaming.
    """

    model: str = MODEL
    timeout_seconds: float = 300.0

    @property
    def _llm_type(self) -> str:
        return "claude-code"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Runnable[Any, Any]:
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return self.bind(
            ls_structured=schema.__name__, json_schema=schema.model_json_schema()
        ) | RunnableLambda(lambda m: schema.model_validate_json(m.text), name="parse")

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return asyncio.run(self._agenerate(messages, stop, None, **kwargs))

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        system = "\n".join(m.text for m in messages if isinstance(m, SystemMessage))
        turns = _transcript([m for m in messages if not isinstance(m, SystemMessage)])
        if schema := kwargs.get("json_schema"):
            result = await self._run(system or "Follow the request.", turns, schema)
            message = AIMessage(json.dumps(_structured_reply(result)))
        else:
            tools = [tool["function"] for tool in kwargs.get("tools", [])]
            system += _PROTOCOL.format(tools=json.dumps(tools))
            result = await self._run(system, turns, _reply_schema([t["name"] for t in tools]))
            reply = _structured_reply(result)
            message = AIMessage(
                reply["text"],
                tool_calls=[
                    call(c["name"], **json.loads(c["arguments"] or "{}"))
                    for c in reply["tool_calls"]
                ],
            )
        usage = result.get("usage") or {}
        fields = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        read = sum(int(usage.get(name) or 0) for name in fields)
        written = int(usage.get("output_tokens") or 0)
        message.usage_metadata = {
            "input_tokens": read,
            "output_tokens": written,
            "total_tokens": read + written,
        }
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _run(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        executable = shutil.which("claude")
        if executable is None:
            raise ClaudeCodeError("The command 'claude' was not found.")
        # An empty folder, so that no project instructions reach the prompt.
        with tempfile.TemporaryDirectory(prefix="langgraph-lab-") as folder:
            process = await asyncio.create_subprocess_exec(
                executable,
                "--print",
                *("--output-format", "json"),
                *("--model", self.model),
                *("--effort", EFFORT),
                *("--system-prompt", system),
                *("--json-schema", json.dumps(schema)),
                *("--tools", ""),
                *("--setting-sources", ""),
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--no-session-persistence",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=folder,
            )
            try:
                output, errors = await asyncio.wait_for(
                    process.communicate(prompt.encode()), self.timeout_seconds
                )
            except TimeoutError:
                raise ClaudeCodeError("Claude Code did not answer in time.") from None
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            detail = errors.decode(errors="replace").strip()[-300:]
            raise ClaudeCodeError(f"Claude Code gave no result. {detail}") from None


def _structured_reply(result: dict[str, Any]) -> dict[str, Any]:
    if result.get("is_error"):
        raise ClaudeCodeError(str(result.get("result") or result.get("subtype") or "unknown"))
    if result.get("stop_reason") == "refusal":
        raise ClaudeCodeError("The model declined this request.")
    reply = result.get("structured_output")
    if not isinstance(reply, dict):
        raise ClaudeCodeError("Claude Code replied in an unexpected form.")
    return reply


def _reply_schema(tool_names: list[str]) -> dict[str, Any]:
    name: dict[str, Any] = {"type": "string"}
    if tool_names:
        name["enum"] = tool_names
    one_call = {
        "type": "object",
        "properties": {"name": name, "arguments": {"type": "string"}},
        "required": ["name", "arguments"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "tool_calls": {"type": "array", "items": one_call},
        },
        "required": ["text", "tool_calls"],
        "additionalProperties": False,
    }


def _transcript(messages: Sequence[BaseMessage]) -> str:
    """The conversation as JSON lines. JSON keeps text in a result from posing as another turn."""
    lines = []
    for message in messages:
        turn: dict[str, Any] = {"role": message.type, "text": message.text}
        if isinstance(message, AIMessage) and message.tool_calls:
            turn["tool_calls"] = [
                {"id": c["id"], "name": c["name"], "arguments": c["args"]}
                for c in message.tool_calls
            ]
        if isinstance(message, ToolMessage):
            turn |= {"tool_call_id": message.tool_call_id, "status": message.status}
        lines.append(json.dumps(turn, ensure_ascii=False))
    return "\n".join(lines)
