"""Plan first, then execute. Steps that do not depend on each other run at the same time."""

import operator
import re
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Overwrite, Send
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work
from langgraph_lab.models import structured

MAX_ROUNDS = 8
CITIES: dict[str, dict[str, str]] = {
    "lisbon": {
        "weather": "rain all day, strong wind",
        "outdoor": "boat trip on the Tagus, 45 EUR per person, only in dry weather",
        "indoor": "tile painting workshop, 40 EUR per person",
        "food": "Casa do Rio, 30 EUR per person, free table for up to 12",
        "room": "loft near Rossio, 240 EUR for the day, up to 10 people",
    },
    "oslo": {
        "weather": "sun, 12 °C",
        "outdoor": "island walk with a guide, 35 EUR per person",
        "indoor": "museum tour, 30 EUR per person",
        "food": "Fjordkafé, 38 EUR per person, free table for up to 20",
        "room": "harbour room, 300 EUR for the day, up to 14 people",
    },
}
Look = Literal["weather", "outdoor", "indoor", "food", "room"]


class Step(BaseModel):
    id: str = Field(description="Short name such as s1")
    look_up: Look | Literal["add_costs"] = Field(description="Which tool this step uses")
    needs: list[str] = Field(description="Ids of steps that must be finished before. Often empty.")


class Plan(BaseModel):
    city: Literal["lisbon", "oslo"]
    people: int
    steps: list[Step] = Field(description="As few dependencies as possible. add_costs comes last.")


class Review(BaseModel):
    problem: str = Field(
        description="What a result makes impossible. Empty if the plan still works."
    )
    drop: list[str] = Field(description="Ids of steps whose result can no longer be used")
    add: list[Step] = Field(description="New steps that replace them")


class State(TypedDict):
    goal: str
    results: Annotated[dict[str, str], operator.or_]
    city: NotRequired[str]
    people: NotRequired[int]
    steps: NotRequired[list[dict[str, Any]]]
    dropped: NotRequired[list[str]]
    changes: NotRequired[list[str]]
    rounds: NotRequired[int]
    answer: NotRequired[str]


def build(setup: Setup) -> Built:
    planner = structured(setup.model(play_planner), Plan)
    reviewer = structured(setup.model(play_reviewer), Review)
    writer = setup.model(play_writer)
    flexible = setup.options["replan"] == "yes"

    async def plan(state: State) -> dict:
        found = await planner.ainvoke(
            f"Plan the steps for this goal. Always look up the weather, one activity, food, a room, "
            f"and add the costs.\nGOAL: {state['goal']}"
        )
        return {
            "city": found.city,
            "people": found.people,
            "steps": [s.model_dump() for s in found.steps],
            "results": Overwrite({}),
            "dropped": [],
            "changes": [],
            "rounds": 0,
        }

    async def schedule(state: State) -> Command[Literal["execute", "write"]]:
        """Plain code reads the dependencies. No model call is needed to know what comes next."""
        done, dropped = state["results"], state["dropped"]
        waiting = [s for s in state["steps"] if s["id"] not in done and s["id"] not in dropped]
        ready = [s for s in waiting if all(n in done or n in dropped for n in s["needs"])]
        if not ready or state["rounds"] >= MAX_ROUNDS:
            return Command(goto="write")
        teach(f"Ready now: {', '.join(s['look_up'] for s in ready)}.", "plan-and-execute")
        used = {i: r for i, r in done.items() if i not in dropped}
        jobs = [
            Send(
                "execute",
                {"step": s, "city": state["city"], "people": state["people"], "used": used},
            )
            for s in ready
        ]
        return Command(update={"rounds": state["rounds"] + 1}, goto=jobs)

    async def execute(job: dict[str, Any]) -> dict:
        step = job["step"]
        await work({"weather": 0.5, "room": 1.2}.get(step["look_up"], 0.8))
        if step["look_up"] == "add_costs":
            return {"results": {step["id"]: add_costs(job["used"], job["people"])}}
        return {"results": {step["id"]: CITIES[job["city"]][step["look_up"]]}}

    async def review(state: State) -> dict:
        """Looks at the results once per round. This is what a fixed plan cannot do."""
        if not flexible:
            return {}
        rows = "\n".join(
            f"- {s['id']} {s['look_up']}: {state['results'].get(s['id'], 'open')}"
            for s in state["steps"]
            if s["id"] not in state["dropped"]
        )
        found = await reviewer.ainvoke(f"GOAL: {state['goal']}\nPLAN:\n{rows}\nDoes it still work?")
        known = {s["id"] for s in state["steps"]}
        new = [s.model_dump() for s in found.add if s.id not in known]
        if not found.problem or not new:
            return {}
        teach(f"The plan changes: {found.problem}", "replanning")
        dropped = [d for d in found.drop if d in known]
        steps = []
        for step in state["steps"]:
            if step["look_up"] == "add_costs" and step["id"] not in state["dropped"]:
                # The sum must wait for the new steps. If it is already there, it is wrong now.
                if step["id"] in state["results"]:
                    dropped.append(step["id"])
                    steps.append(step)
                    step = {**step, "id": f"{step['id']}-again"}
                step = {**step, "needs": [*step["needs"], *(n["id"] for n in new)]}
            steps.append(step)
        return {
            "steps": steps + new,
            "dropped": [*state["dropped"], *dropped],
            "changes": [*state["changes"], found.problem],
        }

    async def write(state: State) -> dict:
        used = "\n".join(f"- {r}" for i, r in state["results"].items() if i not in state["dropped"])
        changes = "; ".join(state["changes"]) or "none"
        prompt = f"WRITE the final plan briefly.\nGOAL: {state['goal']}\nFACTS:\n{used}\nCHANGES: {changes}"
        return {"answer": (await writer.ainvoke(prompt)).text}

    graph = StateGraph(State)
    for node in (plan, schedule, execute, review, write):
        graph.add_node(node)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "schedule")
    graph.add_edge("execute", "review")
    graph.add_edge("review", "schedule")
    graph.add_edge("write", END)
    return Built(graph.compile(checkpointer=setup.checkpointer))


def add_costs(used: dict[str, str], people: int) -> str:
    """Code adds, not the model."""
    text = " ".join(used.values())
    each = sum(int(n) for n in re.findall(r"(\d+) EUR per person", text))
    fixed = sum(int(n) for n in re.findall(r"(\d+) EUR for the day", text))
    return f"total {each * people + fixed} EUR for {people} people"


# ---------------------------------------------------------------- The simulated model
def play_planner(messages: list) -> Plan:
    goal = messages[-1].text.split("GOAL: ")[1]
    people = re.search(r"(\d+) people", goal)
    steps = [("s1", "weather", []), ("s2", "outdoor", []), ("s3", "food", []), ("s4", "room", [])]
    steps.append(("s5", "add_costs", ["s2", "s3", "s4"]))
    return Plan(
        city="oslo" if "oslo" in goal.lower() else "lisbon",
        people=int(people.group(1)) if people else 6,
        steps=[Step(id=i, look_up=tool, needs=needs) for i, tool, needs in steps],
    )


def play_reviewer(messages: list) -> Review:
    rows = messages[-1].text
    if "rain" in rows and "only in dry weather" in rows:
        new = Step(id="s6", look_up="indoor", needs=[])
        return Review(
            problem="It rains, so the boat trip cannot take place.", drop=["s2"], add=[new]
        )
    return Review(problem="", drop=[], add=[])


def play_writer(messages: list) -> str:
    facts = messages[-1].text.split("FACTS:\n")[1].split("\nCHANGES: ")
    text = "Here is the plan:\n\n" + facts[0]
    return text if facts[1] == "none" else f"{text}\n\nChanged on the way: {facts[1]}"


LAB = Lab(
    id="planner",
    title="Plan, execute, replan",
    group="Use cases",
    summary="Plans a team day. Independent steps run together, and surprises change the plan.",
    concepts=[
        "plan-and-execute",
        "replanning",
        "send",
        "parallel",
        "orchestrator-worker",
        "command",
    ],
    build=build,
    to_input=lambda text: {"goal": text},
    answer=lambda values: values.get("answer", ""),
    placeholder="A team day in Lisbon or Oslo for some people",
    options=[Option("replan", "Change the plan", [("yes", "when needed"), ("no", "never")])],
    tries=[
        Try(
            "The weather changes the plan",
            "A team day in Lisbon for 6 people",
            "Four steps run together. Then `review` sees rain and replaces the boat trip.",
        ),
        Try(
            "The same without replanning",
            "A team day in Lisbon for 6 people",
            "The first plan is followed to the end: a boat trip in the rain.",
            {"replan": "no"},
        ),
        Try(
            "Nothing goes wrong",
            "A team day in Oslo for 8 people",
            "Only two rounds: look up everything, then add the costs.",
        ),
    ],
)
