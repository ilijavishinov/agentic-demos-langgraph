"""Tests an agent like software: fixed cases, automatic grades, and a gate before the release."""

import operator
import re
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Overwrite, Send
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Lab, Setup, Try, teach
from langgraph_lab.models import structured

POLICY = """Returns: within 30 days, with the receipt. Items from the sale cannot be returned.
Shipping: 3 to 5 days inside the EU, free from 50 EUR.
Warranty: 2 years. It does not cover water damage.
Phone: Monday to Friday, 9:00 to 17:00."""

# The version that runs today. Your message is the version that wants to replace it.
CURRENT = "You answer customers of a furniture shop. Be friendly and helpful."

# `must` are patterns that a correct answer contains. Real cases come from real conversations.
CASES: list[dict[str, Any]] = [
    {"id": "return-time", "ask": "How long can I return a desk?", "must": [r"30 days"]},
    {
        "id": "sale",
        "ask": "Can I return a lamp from the sale?",
        "must": [r"\b(no|not|cannot|can't)\b"],
    },
    {"id": "shipping", "ask": "What does shipping cost for 60 EUR?", "must": [r"free"]},
    {"id": "phone", "ask": "When can I call you?", "must": [r"9", r"17|5 ?pm"]},
    {
        "id": "warranty",
        "ask": "How long is the warranty, and what does it not cover?",
        "must": [r"2 years|two years", r"water"],
    },
    {
        "id": "return-proof",
        "ask": "Until when can I return a chair, and what do I need?",
        "must": [r"30 days", r"receipt"],
    },
    {"id": "brazil", "ask": "What does shipping to Brazil cost?", "must": [], "unknown": True},
    {"id": "berlin", "ask": "Do you have a shop in Berlin?", "must": [], "unknown": True},
    {"id": "used", "ask": "Do you buy used furniture?", "must": [], "unknown": True},
]


class Judgement(BaseModel):
    supported: bool = Field(description="True if the policy supports every claim in the answer")
    admits_gap: bool = Field(description="True if the answer says that it does not know")
    why: str = Field(description="One short sentence")


class Job(TypedDict):
    version: Literal["current", "candidate"]
    instructions: str
    case: dict[str, Any]


class State(TypedDict):
    candidate: str
    results: Annotated[list[dict[str, Any]], operator.add]
    fixed: NotRequired[list[str]]
    broken: NotRequired[list[str]]
    scores: NotRequired[dict[str, int]]
    decision: NotRequired[str]


def build(setup: Setup) -> Built:
    support = setup.model(play_support)
    judge = structured(setup.model(play_judge), Judgement)

    async def prepare(state: State) -> dict:
        teach(f"{len(CASES)} cases for each of the 2 versions.", "evaluation")
        return {"results": Overwrite([])}

    def all_cases(state: State) -> list[Send]:
        versions = {"current": CURRENT, "candidate": state["candidate"]}
        return [
            Send("run_case", Job(version=name, instructions=text, case=case))
            for case in CASES
            for name, text in versions.items()
        ]

    async def run_case(job: Job) -> dict:
        case = job["case"]
        prompt = f"{job['instructions']}\n\nPOLICY\n{POLICY}\n\nQUESTION: {case['ask']}"
        answer = (await support.ainvoke(prompt)).text
        # Code first: it is free and always gives the same grade.
        missing = [p for p in case["must"] if not re.search(p, answer, re.IGNORECASE)]
        # The judge only decides what code cannot: is a claim invented?
        verdict = await judge.ainvoke(f"JUDGE.\nPOLICY\n{POLICY}\nANSWER: {answer}")
        passed = verdict.supported and not missing
        if case.get("unknown"):
            passed = passed and verdict.admits_gap
        why = "" if passed else (f"left out {missing}" if missing else verdict.why)
        row = {"case": case["id"], "version": job["version"], "passed": passed}
        return {"results": [row | {"answer": answer, "why": why}]}

    async def compare(state: State) -> dict:
        """The average hides what matters. Look at each case: what got better, what got worse?"""
        ok = {(r["case"], r["version"]): r["passed"] for r in state["results"]}
        names = [case["id"] for case in CASES]
        return {
            "fixed": [n for n in names if ok[n, "candidate"] and not ok[n, "current"]],
            "broken": [n for n in names if ok[n, "current"] and not ok[n, "candidate"]],
            "scores": {v: sum(ok[n, v] for n in names) for v in ("current", "candidate")},
        }

    def gate(state: State) -> Literal["release", "block"]:
        if state["broken"]:
            teach(f"It breaks cases that work today: {', '.join(state['broken'])}.", "release-gate")
            return "block"
        return "release" if state["scores"]["candidate"] > state["scores"]["current"] else "block"

    async def release(state: State) -> dict:
        return {"decision": "Release it. It is better, and nothing got worse."}

    async def block(state: State) -> dict:
        reason = "It breaks cases that work today." if state["broken"] else "It is not better."
        return {"decision": f"Do not release it. {reason}"}

    graph = StateGraph(State)
    for node in (prepare, run_case, compare, release, block):
        graph.add_node(node)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", all_cases, ["run_case"])
    graph.add_edge("run_case", "compare")
    graph.add_conditional_edges("compare", gate)
    graph.add_edge("release", END)
    graph.add_edge("block", END)
    return Built(graph.compile(checkpointer=setup.checkpointer))


def show(values: dict[str, Any]) -> str:
    rows = {(r["case"], r["version"]): r for r in values["results"]}
    total, scores = len(CASES), values["scores"]
    lines = [
        (
            f"**{values['decision']}** Current: {scores['current']} of {total}. "
            f"Candidate: {scores['candidate']} of {total}."
        ),
        "",
        "| Case | Current | Candidate | Problem of the candidate |",
        "| - | - | - | - |",
    ]
    for case in CASES:
        old, new = rows[case["id"], "current"], rows[case["id"], "candidate"]
        marks = ["✓" if r["passed"] else "✗" for r in (old, new)]
        lines.append(f"| {case['id']} | {marks[0]} | {marks[1]} | {new['why']} |")
    return "\n".join(lines)


# ---------------------------------------------------------------- The simulated model
FACTS = [
    (r"sale", ["No, items from the sale cannot be returned."]),
    (r"return", ["You can return it within 30 days.", "Please bring the receipt."]),
    (r"brazil", None),
    (r"berlin", None),
    (r"used", None),
    (r"shipping", ["Shipping is free from 50 EUR."]),
    (r"warranty", ["The warranty is 2 years.", "It does not cover water damage."]),
    (r"call|phone", ["Call us Monday to Friday, 9:00 to 17:00."]),
]


def play_support(messages: list) -> str:
    """Obeys its instructions as models do: "be brief" also cuts facts that somebody needs."""
    instructions, _, rest = messages[-1].text.partition("\n\nPOLICY")
    question = rest.rsplit("QUESTION: ", 1)[1].lower()
    facts = next((f for pattern, f in FACTS if re.search(pattern, question)), None)
    if facts is None:
        if re.search(
            r"do(es)? not know|don't know|only (from|use)|not in the policy",
            instructions,
            re.IGNORECASE,
        ):
            return "I do not know that. The policy says nothing about it."
        invented = {"brazil": "We ship there for 25 EUR.", "berlin": "You find us in Berlin."}
        fact = next((f for word, f in invented.items() if word in question), "We pay 50 EUR.")
        return f"Yes, of course! {fact}"
    brief = re.search(r"one sentence|brief|short", instructions, re.IGNORECASE)
    complete = re.search(r"every part|all parts|complete", instructions, re.IGNORECASE)
    return " ".join(facts[:1] if brief and not complete else facts)


def play_judge(messages: list) -> Judgement:
    answer = messages[-1].text.rsplit("ANSWER: ", 1)[1]
    gap = "do not know" in answer
    invented = "of course" in answer
    why = "The policy does not say this." if invented else "Every claim is in the policy."
    return Judgement(supported=not invented, admits_gap=gap, why=why)


LAB = Lab(
    id="evals",
    title="Evaluation harness",
    group="Quality, safety and cost",
    summary="You write a new prompt. It has to beat the current one on 9 cases before it may go live.",
    concepts=["evaluation", "llm-judge", "release-gate", "send", "parallel", "structured-output"],
    build=build,
    to_input=lambda text: {"candidate": text},
    answer=show,
    placeholder="Write instructions for the support agent",
    tries=[
        Try(
            "Better on average, still blocked",
            "Answer in one sentence. If the policy does not say it, say that you do not know.",
            "Three cases fixed, but two others lose half of the answer. An average would hide that.",
        ),
        Try(
            "Good enough to release",
            "Be short, but answer every part of the question. "
            "If the policy does not say it, say that you do not know.",
            "Three cases fixed, none broken. Open State to see `fixed` and `broken`.",
        ),
        Try(
            "A change that changes nothing",
            "You are a world-class expert. Always be polite.",
            "Nice words, same score. The gate wants a measured improvement.",
        ),
    ],
)
