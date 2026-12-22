"""The same question twice: with one tool call after another, or with one program that calls them."""

import json
import operator
import random
from typing import Annotated, Any, Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import Overwrite

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work
from langgraph_lab.models import call
from langgraph_lab.sandbox import HELP, Sandbox, SandboxError

TEAM = ["Ada", "Bo", "Cem", "Dana", "Eli", "Fay", "Gus", "Hana"]
BUDGETS = {"junior": 2800, "senior": 3200}
_dice = random.Random(7)  # Always the same numbers.
LEVELS = {name: _dice.choice(["junior", "senior"]) for name in TEAM}
EXPENSES = {
    name: [
        {
            "day": f"2026-{_dice.randint(7, 9):02}-{_dice.randint(1, 28):02}",
            "what": _dice.choice(["hotel", "train", "flight", "food", "taxi"]),
            "city": _dice.choice(["Berlin", "Lisbon", "Oslo", "Vienna"]),
            "euro": _dice.randint(20, 260),
        }
        for _ in range(20)
    ]
    for name in TEAM
}


@tool
async def get_team() -> list[dict[str, str]]:
    """All people of the team: [{"name": ..., "level": "junior" or "senior"}]."""
    await work(0.3)
    return [{"name": name, "level": level} for name, level in LEVELS.items()]


@tool
async def get_budget(level: str) -> int:
    """The travel budget in EUR for one quarter, for the level "junior" or "senior"."""
    await work(0.2)
    return BUDGETS[level]


@tool
async def get_expenses(name: str) -> list[dict[str, Any]]:
    """All travel expenses of a person in the last quarter: [{"day", "what", "city", "euro"}]."""
    await work(0.2)
    return EXPENSES[name]


@tool
def run_program(code: str) -> str:
    """Run a program in the sandbox. Returns what it prints."""
    raise NotImplementedError  # The node `sandbox` does it.


TOOLS = {t.name: t for t in (get_team, get_budget, get_expenses)}
SYSTEM = "You answer questions about travel costs. Use the tools. Answer briefly, with the numbers."
GUIDE = f"{SYSTEM}\nWrite one program for run_program that does everything.\n{HELP}\nTools:\n" + (
    "\n".join(f"- {t.name}({', '.join(t.args)}): {t.description}" for t in TOOLS.values())
)


class State(MessagesState):
    tokens: Annotated[int, operator.add]


def build(setup: Setup) -> Built:
    with_code = setup.options["mode"] == "program"
    model = setup.model(play_agent).bind_tools([run_program] if with_code else [*TOOLS.values()])

    async def begin(state: State) -> dict:
        return {"tokens": Overwrite(0)}

    async def agent(state: State) -> dict:
        system = SystemMessage(GUIDE if with_code else SYSTEM)
        reply = await model.ainvoke([system, *state["messages"]])
        read = (reply.usage_metadata or {}).get("input_tokens", 0)
        return {"messages": [reply], "tokens": read}

    def go_on(state: State) -> Literal["tools", "sandbox", "__end__"]:
        if not state["messages"][-1].tool_calls:
            return END
        return "sandbox" if with_code else "tools"

    async def tools(state: State) -> dict:
        """Each result goes into the messages, so the model reads every row of it."""
        results = []
        for c in state["messages"][-1].tool_calls:
            try:
                results.append(await TOOLS[c["name"]].ainvoke({**c, "type": "tool_call"}))
            except (LookupError, TypeError, ValueError) as error:
                text = f"{type(error).__name__}: {error}"
                results.append(ToolMessage(text, tool_call_id=c["id"], status="error"))
        return {"messages": results}

    async def sandbox(state: State) -> dict:
        """The tools run here, out of sight of the model. Only the printed text goes back."""

        def door(name: str):
            async def use(*args: Any, **options: Any) -> Any:
                named = dict(zip(TOOLS[name].args, args, strict=False)) | options
                return await TOOLS[name].ainvoke(named)

            return use

        results = []
        for c in state["messages"][-1].tool_calls:
            box = Sandbox({name: door(name) for name in TOOLS})
            try:
                output = await box.run(c["args"].get("code", ""))
                teach(
                    f"{box.calls} tool calls in one program. The model reads {len(output)} characters.",
                    "code-mode",
                )
                results.append(ToolMessage(output or "Nothing was printed.", tool_call_id=c["id"]))
            except SandboxError as error:
                teach(f"The sandbox stops the program: {error}", "sandbox")
                results.append(ToolMessage(str(error), tool_call_id=c["id"], status="error"))
        return {"messages": results}

    graph = StateGraph(State)
    for node in (begin, agent, tools, sandbox):
        graph.add_node(node)
    graph.add_edge(START, "begin")
    graph.add_edge("begin", "agent")
    graph.add_conditional_edges("agent", go_on)
    graph.add_edge("tools", "agent")
    graph.add_edge("sandbox", "agent")
    return Built(graph.compile(checkpointer=setup.checkpointer))


def show(values: dict[str, Any]) -> str:
    text = f"{values['messages'][-1].text}\n\n**Tokens that the model read:** {values['tokens']}"
    start = max(i for i, m in enumerate(values["messages"]) if isinstance(m, HumanMessage))
    programs = [
        c["args"].get("code", "")
        for m in values["messages"][start:]
        if isinstance(m, AIMessage)
        for c in m.tool_calls
        if c["name"] == "run_program"
    ]
    return text + "".join(f"\n\n```python\n{p.strip()}\n```" for p in programs)


# ---------------------------------------------------------------- The simulated model
PROGRAM = """
budgets = {"junior": get_budget("junior"), "senior": get_budget("senior")}
for person in get_team():
    spent = sum(e["euro"] for e in get_expenses(person["name"]))
    budget = budgets[person["level"]]
    if spent > budget:
        print(f"{person['name']}: {spent} EUR, budget {budget} EUR")
"""
FIRST_TRY = PROGRAM.replace("for person", "import statistics\nfor person")
BAD_PROGRAM = 'print(open("/etc/passwd").read())'


def play_agent(messages: list) -> AIMessage:
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    question = messages[start].text.lower()
    results = [m for m in messages[start:] if isinstance(m, ToolMessage)]
    if "run_program" in messages[0].text:
        if "passw" in question:
            if results:
                return AIMessage("That is not possible here. The program can only use my tools.")
            return AIMessage("", tool_calls=[call("run_program", code=BAD_PROGRAM)])
        if not results or results[-1].status == "error":
            first = not results and "average" in question
            return AIMessage(
                "", tool_calls=[call("run_program", code=FIRST_TRY if first else PROGRAM)]
            )
        return AIMessage(f"Over budget:\n\n{_as_list(results[-1].text.splitlines())}")
    if not results:
        return AIMessage("", tool_calls=[call("get_team")])
    team = json.loads(results[0].text)
    if len(results) == 1:
        calls = [call("get_budget", level=level) for level in BUDGETS]
        calls += [call("get_expenses", name=person["name"]) for person in team]
        return AIMessage("", tool_calls=calls)
    budgets = {level: int(m.text) for level, m in zip(BUDGETS, results[1:3], strict=True)}
    lines = []
    for person, m in zip(team, results[3:], strict=True):
        spent = sum(e["euro"] for e in json.loads(m.text))
        if spent > budgets[person["level"]]:
            lines.append(f"{person['name']}: {spent} EUR, budget {budgets[person['level']]} EUR")
    return AIMessage(f"Over budget:\n\n{_as_list(lines)}")


def _as_list(lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines) or "- nobody"


QUESTION = "Who spent more on travel than their budget?"
LAB = Lab(
    id="code-mode",
    title="Code mode",
    group="Agents and orchestration",
    summary="Eight people, 160 expenses. Call the tools one by one, or write one program that does.",
    concepts=["code-mode", "sandbox", "tool-calling", "tool-error", "self-correction"],
    build=build,
    to_input=lambda text: {"messages": [HumanMessage(text)], "tokens": 0},
    answer=show,
    placeholder="Ask about the travel costs of the team",
    options=[
        Option("mode", "The agent", [("tools", "calls tools"), ("program", "writes a program")])
    ],
    tries=[
        Try(
            "Tool by tool",
            QUESTION,
            "Open the last model call in Trace: all 160 expenses are in the prompt.",
        ),
        Try(
            "One program",
            QUESTION,
            "Same answer. Compare the tokens that the model read.",
            {"mode": "program"},
        ),
        Try(
            "The first program fails",
            "Who spent more than their budget? I do not need the average.",
            "The sandbox has no `import`. The error goes back, and the model repairs its program.",
            {"mode": "program"},
        ),
        Try(
            "A program that wants too much",
            "Show me the password file of this computer",
            "`open` does not exist in the sandbox. Nothing has to be forbidden.",
            {"mode": "program"},
        ),
    ],
)
