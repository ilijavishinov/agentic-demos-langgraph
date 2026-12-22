"""An on-call agent: several theories at once, evidence for and against, and one careful repair."""

import asyncio
import operator
import re
from typing import Annotated, Literal, NotRequired, TypedDict

from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Overwrite, Send, TimeoutPolicy, interrupt
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work
from langgraph_lab.models import structured

MAX_ROUNDS = 2
Source = Literal["deploys", "database", "logs", "certificates", "status_page"]
Action = Literal["roll_back_deploy", "renew_certificate", "restart_service", "nothing"]

# What each system would answer. The real cause is in there, together with false trails.
SYSTEMS: dict[str, dict[str, str]] = {
    "checkout": {
        "deploys": "14:02 deploy 812 of checkout: 'connection pool size 50 -> 5'. No other deploys.",
        "database": "CPU 22 %, normal. 5 of 5 connections of checkout in use, 340 requests wait.",
        "logs": "From 14:03: 'timeout while waiting for a database connection' 1200 times.",
        "certificates": "All valid for more than 60 days.",
        "status_page": "Payment provider: all systems work.",
    },
    "login": {
        "deploys": "No deploys in the last 3 days.",
        "database": "CPU 18 %, normal. No waiting requests.",
        "logs": "From 00:00: 'TLS handshake failed' between login and the user service.",
        "certificates": "user-service.internal expired today at 00:00.",
        "status_page": "Payment provider: all systems work.",
    },
}
# Asked when the first source does not answer.
SECOND_SOURCES = {"status_page": "The status page is silent. Our own test payment worked in 0.4 s."}
CURE = {"checkout": "roll_back_deploy", "login": "renew_certificate"}


class Theory(BaseModel):
    claim: str = Field(description="A possible cause in one sentence")
    source: Source = Field(description="The one place that can prove it wrong")


class Theories(BaseModel):
    theories: list[Theory] = Field(description="2 or 3 different causes, each with another source")


class Finding(BaseModel):
    supports: Literal["yes", "no", "unclear"]
    because: str = Field(description="The fact in the data that decides it, in one sentence")


class Verdict(BaseModel):
    cause: str = Field(description="The cause that the evidence shows. Empty if none is proven.")
    action: Action = Field(description="The smallest repair that fits the cause")


class State(TypedDict):
    alert: str
    evidence: Annotated[list[dict[str, str]], operator.add]
    unanswered: Annotated[list[dict[str, str]], operator.add]
    round: NotRequired[int]
    theories: NotRequired[list[dict[str, str]]]
    cause: NotRequired[str]
    action: NotRequired[str]
    report: NotRequired[str]


def service_of(alert: str) -> str:
    return "login" if re.search(r"log ?in|sign", alert, re.IGNORECASE) else "checkout"


def build(setup: Setup) -> Built:
    thinker = structured(setup.model(play_thinker), Theories)
    checker = structured(setup.model(play_checker), Finding)
    judge = structured(setup.model(play_judge), Verdict)
    hanging = setup.options["trouble"] == "hang"

    async def suspect(state: State) -> Command[Literal["investigate"]]:
        """Several theories at the start. One alone makes people and models see only that one."""
        known = "\n".join(
            f"- {e['claim']}: {e['supports']}, {e['because']}" for e in state["evidence"]
        )
        found = await thinker.ainvoke(
            f"ALERT: {state['alert']}\nALREADY CHECKED:\n{known or '- nothing'}\n"
            "Name possible causes with a source that was not checked yet."
        )
        theories = [t.model_dump() for t in found.theories[:3]]
        jobs = [Send("investigate", {**t, "alert": state["alert"]}) for t in theories]
        return Command(update={"round": state["round"] + 1, "theories": theories}, goto=jobs)

    async def check(theory: dict[str, str], data: str) -> dict[str, str]:
        finding = await checker.ainvoke(
            f"ALERT: {theory['alert']}\nTHEORY: {theory['claim']}\nDATA: {data}\n"
            "Look for facts against the theory first."
        )
        return {**_plain(theory), **finding.model_dump()}

    async def investigate(theory: dict[str, str]) -> dict:
        """Only reads. Nothing in this node can make the incident worse."""
        await work(0.7)
        if hanging and theory["source"] == "status_page":
            await asyncio.sleep(60)  # The timeout below ends this.
        data = SYSTEMS[service_of(theory["alert"])][theory["source"]]
        return {"evidence": [await check(theory, data)]}

    def no_answer(
        theory: dict[str, str], error: NodeError
    ) -> Command[Literal["second_source", "weigh"]]:
        """A source that is down must not stop the investigation."""
        if theory["source"] in SECOND_SOURCES:
            teach(f"{theory['source']} did not answer. Another source is asked.", "error-handler")
            # A plain goto. `weigh` would not wait for a Send, in spite of its `defer`.
            return Command(update={"unanswered": [theory]}, goto="second_source")
        row = {**_plain(theory), "supports": "unclear", "because": "The source did not answer."}
        return Command(update={"evidence": [row]}, goto="weigh")

    async def second_source(state: State) -> dict:
        """Makes this branch one step longer than the others. That is why `weigh` needs `defer`."""
        await work(0.7)
        checks = [check(t, SECOND_SOURCES[t["source"]]) for t in state["unanswered"]]
        return {"evidence": await asyncio.gather(*checks), "unanswered": Overwrite([])}

    async def weigh(state: State) -> Command[Literal["suspect", "approve", "report"]]:
        rows = "\n".join(
            f"- {e['claim']} [{e['source']}]: {e['supports']}, {e['because']}"
            for e in state["evidence"]
        )
        verdict = await judge.ainvoke(f"ALERT: {state['alert']}\nEVIDENCE:\n{rows}")
        if verdict.cause:
            update = {"cause": verdict.cause, "action": verdict.action}
            return Command(
                update=update, goto="report" if verdict.action == "nothing" else "approve"
            )
        if state["round"] < MAX_ROUNDS:
            teach(
                "No theory is proven, so a new round starts with other sources.",
                "hypothesis-testing",
            )
            return Command(goto="suspect")
        return Command(update={"cause": "", "action": "nothing"}, goto="report")

    async def approve(state: State) -> Command[Literal["repair", "report"]]:
        reply = interrupt(
            {
                "question": f"Do this in production: {state['action'].replace('_', ' ')}?",
                "details": {"cause": state["cause"]},
                "actions": ["approve", "reject"],
            }
        )
        if reply["action"] == "approve":
            return Command(goto="repair")
        return Command(update={"action": "nothing"}, goto="report")

    async def repair(state: State) -> dict:
        """The only node that writes. It checks the effect instead of believing in it."""
        await work(0.9)
        worked = CURE[service_of(state["alert"])] == state["action"]
        after = "errors fell to 0.1 %" if worked else "nothing changed, please take over"
        return {"report": f"Done: {state['action'].replace('_', ' ')}. Checked again: {after}."}

    async def report(state: State) -> dict:
        lines = [f"**Cause:** {state['cause'] or 'not found, a person has to take over'}", ""]
        lines += ["| Theory | Source | Holds | Because |", "| - | - | - | - |"]
        lines += [
            f"| {e['claim']} | {e['source'].replace('_', ' ')} | {e['supports']} | {e['because']} |"
            for e in state["evidence"]
        ]
        result = state.get("report") or "Nothing was changed."
        return {"report": "\n".join(lines) + f"\n\n**Repair:** {result}"}

    async def receive(state: State) -> dict:
        empty = {"evidence": Overwrite([]), "unanswered": Overwrite([])}
        return {**empty, "round": 0, "cause": "", "action": "", "report": ""}

    graph = StateGraph(State)
    graph.add_node(receive)
    graph.add_node(suspect)
    graph.add_node(
        investigate,
        timeout=TimeoutPolicy(run_timeout=120 if setup.live else 3),
        error_handler=no_answer,
    )
    graph.add_node(second_source)
    # Without `defer`, `weigh` would run once after the quick branches and again after the long one.
    graph.add_node(weigh, defer=True)
    for node in (approve, repair, report):
        graph.add_node(node)
    graph.add_edge(START, "receive")
    graph.add_edge("receive", "suspect")
    graph.add_edge("investigate", "weigh")
    graph.add_edge("second_source", "weigh")
    graph.add_edge("repair", "report")
    graph.add_edge("report", END)
    return Built(
        graph.compile(checkpointer=setup.checkpointer),
        extra_edges=[
            ("investigate", "__error_handler__investigate"),
            ("__error_handler__investigate", "second_source"),
        ],
    )


def _plain(theory: dict[str, str]) -> dict[str, str]:
    return {"claim": theory["claim"], "source": theory["source"]}


# ---------------------------------------------------------------- The simulated model
def play_thinker(messages: list) -> Theories:
    if "ALREADY CHECKED:\n- nothing" in messages[-1].text:
        guesses = [
            ("A new deploy broke it", "deploys"),
            ("The database is overloaded", "database"),
            ("The payment provider is down", "status_page"),
        ]
    else:
        guesses = [("A certificate expired", "certificates"), ("A service refuses calls", "logs")]
    return Theories(theories=[Theory(claim=c, source=s) for c, s in guesses])


def play_checker(messages: list) -> Finding:
    prompt = messages[-1].text
    data = re.search(r"DATA: (.+)", prompt).group(1)
    clues = {
        "deploy": r"pool size",
        "certificate": r"expired",
        "service refuses": r"TLS handshake failed",
        "provider": r"provider: (?!all)",
        "overloaded": r"CPU (8|9)\d",
    }
    claim = re.search(r"THEORY: (.+)", prompt).group(1).lower()
    pattern = next((p for word, p in clues.items() if word in claim), r"$^")
    return Finding(supports="yes" if re.search(pattern, data) else "no", because=data)


def play_judge(messages: list) -> Verdict:
    rows = messages[-1].text.split("EVIDENCE:\n")[1]
    if "pool size" in rows:
        cause = (
            "Deploy 812 cut the connection pool from 50 to 5, so requests wait for the database."
        )
        return Verdict(cause=cause, action="roll_back_deploy")
    if "expired today" in rows:
        cause = "The certificate of the user service expired at 00:00, so login cannot reach it."
        return Verdict(cause=cause, action="renew_certificate")
    return Verdict(cause="", action="nothing")


LAB = Lab(
    id="incident",
    title="Incident investigator",
    group="Use cases",
    summary="An alert comes in. The agent tests several causes at once and repairs only with your OK.",
    concepts=[
        "hypothesis-testing",
        "read-write-separation",
        "defer",
        "send",
        "timeout",
        "error-handler",
        "human-plan-approval",
    ],
    build=build,
    to_input=lambda text: {"alert": text},
    answer=lambda values: values.get("report", ""),
    placeholder="An alert about checkout or login",
    options=[Option("trouble", "Sources", [("none", "all work"), ("hang", "status page hangs")])],
    tries=[
        Try(
            "Three theories at once",
            "Checkout returns errors since 14:03",
            "The database looks guilty, but its CPU is normal. See the table after you approve.",
        ),
        Try(
            "The first ideas are all wrong",
            "Nobody can log in since midnight",
            "`weigh` finds no proof and sends out a second round with other sources.",
        ),
        Try(
            "One source does not answer",
            "Checkout returns errors since 14:03",
            "After 3 seconds a second source is asked. `weigh` has `defer`, so it waits for this too.",
            {"trouble": "hang"},
        ),
    ],
)
