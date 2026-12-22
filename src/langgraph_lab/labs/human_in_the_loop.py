"""Refunds that a person must approve. Several interrupts can wait at the same time."""

import operator
import re
from collections import defaultdict
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Overwrite, Send, interrupt
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work
from langgraph_lab.models import structured

# Stands for a mail server. It is outside the graph, so no checkpoint can undo what it did.
MAILS: dict[str, list[str]] = defaultdict(list)


class Refund(BaseModel):
    order: str
    amount: float
    reason: str


class Refunds(BaseModel):
    refunds: list[Refund] = Field(description="One entry for each order in the request")


class Decision(BaseModel):
    """What the person may answer. LangGraph checks the answer against this schema."""

    action: Literal["approve", "edit", "reject"]
    amount: float | None = None
    note: str = ""


class State(TypedDict):
    request: str
    refunds: NotRequired[list[dict[str, Any]]]
    decisions: Annotated[list[str], operator.add]
    paid: NotRequired[float]
    mails_sent: NotRequired[int]


def build(setup: Setup) -> Built:
    reader = structured(setup.model(play_reader), Refunds)
    mail_first = setup.options["mail"] == "before"

    async def propose(state: State) -> dict:
        prompt = f"List the refunds this customer asks for (default 25 EUR):\n{state['request']}"
        found = await reader.ainvoke(prompt)
        # Overwrite skips the reducer: it clears decisions of the last request on this thread.
        return {"refunds": [r.model_dump() for r in found.refunds], "decisions": Overwrite([])}

    def one_review_each(state: State) -> list[Send]:
        return [Send("review", refund) for refund in state["refunds"]]

    async def review(refund: dict[str, Any], runtime: Runtime) -> dict:
        thread = runtime.execution_info.thread_id
        if mail_first:
            # WRONG PLACE. On resume the node starts again at its first line, so this runs twice.
            MAILS[thread].append(f"Please review order {refund['order']}")
            teach(
                f"A mail about order {refund['order']} was sent. That is mail number "
                f"{len(MAILS[thread])} on this thread.",
                "idempotency",
            )
        decision = interrupt(
            {
                "question": f"Refund {refund['amount']:.2f} EUR for order {refund['order']}?",
                "details": {"reason": refund["reason"]},
                "actions": ["approve", "edit", "reject"],
                "editable": {"amount": refund["amount"]},
            },
            response_schema=Decision,
        )
        if not mail_first:
            MAILS[thread].append(f"Order {refund['order']}: {decision.action}")
        if decision.action == "reject":
            return {"decisions": [f"{refund['order']} rejected"]}
        amount = (
            decision.amount if decision.action == "edit" and decision.amount else refund["amount"]
        )
        return {"decisions": [f"{refund['order']} refunded {amount:.2f} EUR"]}

    async def pay(state: State, runtime: Runtime) -> dict:
        await work(0.6)
        amounts = [
            float(m) for d in state["decisions"] for m in re.findall(r"refunded ([\d.]+)", d)
        ]
        return {"paid": sum(amounts), "mails_sent": len(MAILS[runtime.execution_info.thread_id])}

    graph = StateGraph(State)
    for node in (propose, review, pay):
        graph.add_node(node)
    graph.add_edge(START, "propose")
    graph.add_conditional_edges("propose", one_review_each, ["review"])
    graph.add_edge("review", "pay")
    graph.add_edge("pay", END)
    # interrupt() needs a checkpointer: the paused state has to live somewhere.
    return Built(graph.compile(checkpointer=setup.checkpointer))


def play_reader(messages: list) -> Refunds:
    text = messages[-1].text.split("\n", 1)[1]
    orders = re.findall(r"\b\d{3,6}\b", text) or ["1001"]
    amounts = [40.0, 15.5, 99.0]
    return Refunds(
        refunds=[
            Refund(order=order, amount=amounts[i % 3], reason="The customer says it arrived broken")
            for i, order in enumerate(orders)
        ]
    )


LAB = Lab(
    id="human-in-the-loop",
    title="Human in the loop",
    group="Memory and persistence",
    summary="interrupt() stops the graph until a person approves, edits or rejects.",
    concepts=[
        "interrupt",
        "command-resume",
        "node-rerun",
        "idempotency",
        "send",
        "overwrite",
        "checkpointer",
    ],
    build=build,
    to_input=lambda text: {"request": text},
    answer=lambda v: (
        f"Done: {', '.join(v.get('decisions', []))}. Paid {v.get('paid', 0):.2f} EUR. "
        f"Mails sent on this thread: {v.get('mails_sent', 0)}."
    ),
    placeholder="Ask for a refund, with order numbers",
    options=[
        Option(
            "mail", "Send the mail", [("before", "before interrupt (bug)"), ("after", "after it")]
        )
    ],
    tries=[
        Try(
            "One approval",
            "Order 1001 arrived broken, please refund it",
            "Approve it. The mail went out twice: `review` runs again from its first line on resume.",
        ),
        Try(
            "Mail after the interrupt",
            "Order 1001 arrived broken, please refund it",
            "The side effect stands behind interrupt() now, so exactly one mail is sent.",
            {"mail": "after"},
        ),
        Try(
            "Two approvals at once",
            "Refund orders 2001 and 2002",
            "Two interrupts wait. Answer them one by one, each through its own id.",
            {"mail": "after"},
        ),
    ],
)
