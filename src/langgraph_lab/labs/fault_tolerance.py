"""An order that survives a shaky network, a hanging service, a dead one, and a crash."""

import asyncio
from collections import Counter
from typing import Literal, NotRequired, TypedDict

from langgraph.errors import NodeError, NodeTimeoutError
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, RetryPolicy, TimeoutPolicy

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work

# Stands for the outside world: how often each service was called on a thread.
CALLS: Counter[str] = Counter()


class State(TypedDict):
    order: str
    stock: NotRequired[str]
    payment: NotRequired[str]
    receipt: NotRequired[str]
    label: NotRequired[str]
    outcome: NotRequired[str]


def build(setup: Setup) -> Built:
    trouble = setup.options["trouble"]

    def count(runtime: Runtime, service: str) -> int:
        key = f"{runtime.execution_info.thread_id}:{service}"
        CALLS[key] += 1
        return CALLS[key]

    async def reserve_stock(state: State) -> dict:
        await work(0.4)
        return {"stock": "reserved", "payment": "", "receipt": "", "label": "", "outcome": ""}

    async def charge_card(state: State, runtime: Runtime) -> dict:
        attempt = runtime.execution_info.node_attempt
        if attempt == 1:
            teach(
                f"First attempt, with the idempotency key `charge:{state['order']}`.", "idempotency"
            )
        else:
            teach(
                f"The last attempt failed. The retry policy starts attempt {attempt} of 3.", "retry"
            )
        await work(0.3)
        if trouble == "flaky" and attempt < 3:
            raise ConnectionError("The card service dropped the connection")
        if trouble == "slow" and attempt < 2:
            await asyncio.sleep(60)  # The timeout below cancels this.
        if trouble == "dead":
            raise ConnectionError("The card service is down")
        return {"payment": f"paid on attempt {attempt}"}

    def compensate(state: State, error: NodeError) -> Command[Literal["release_stock"]]:
        """Runs after the last attempt failed. Undoes earlier steps instead of failing the run."""
        return Command(update={"payment": f"failed: {error.error}"}, goto="release_stock")

    async def release_stock(state: State) -> dict:
        await work(0.4)
        return {"stock": "released", "outcome": "Order cancelled. Nothing was charged."}

    def paid(state: State) -> list[str]:
        return ["send_receipt", "print_label"]

    async def send_receipt(state: State, runtime: Runtime) -> dict:
        await work(0.2)
        return {"receipt": f"mailed {count(runtime, 'receipt')}x"}

    async def print_label(state: State, runtime: Runtime) -> dict:
        await work(0.8)
        if trouble == "crash" and count(runtime, "label") == 1:
            raise RuntimeError("The label printer is out of paper")
        return {"label": "printed"}

    async def finish(state: State) -> dict:
        text = f"Order complete: {state['payment']}, receipt {state['receipt']}, label {state['label']}."
        return {"outcome": text}

    graph = StateGraph(State)
    graph.add_node(reserve_stock)
    graph.add_node(
        charge_card,
        retry_policy=RetryPolicy(
            max_attempts=3, initial_interval=0.4, retry_on=(ConnectionError, NodeTimeoutError)
        ),
        timeout=TimeoutPolicy(run_timeout=1.5),
        error_handler=compensate,
    )
    for node in (release_stock, send_receipt, print_label, finish):
        graph.add_node(node)
    graph.add_edge(START, "reserve_stock")
    graph.add_edge("reserve_stock", "charge_card")
    graph.add_conditional_edges("charge_card", paid, ["send_receipt", "print_label"])
    graph.add_edge(["send_receipt", "print_label"], "finish")
    graph.add_edge("release_stock", END)
    graph.add_edge("finish", END)
    return Built(
        graph.compile(checkpointer=setup.checkpointer),
        extra_edges=[
            ("charge_card", "__error_handler__charge_card"),
            ("__error_handler__charge_card", "release_stock"),
            ("release_stock", END),
        ],
    )


LAB = Lab(
    id="fault-tolerance",
    title="Fault tolerance",
    group="Memory and persistence",
    summary="Retries, timeouts, compensation, and going on after a crash without repeating work.",
    concepts=[
        "retry",
        "timeout",
        "error-handler",
        "pending-writes",
        "durable-execution",
        "idempotency",
    ],
    build=build,
    to_input=lambda text: {"order": text},
    answer=lambda values: values.get("outcome", ""),
    placeholder="Name an order",
    options=[
        Option(
            "trouble",
            "What goes wrong",
            [
                ("flaky", "network fails twice"),
                ("slow", "service hangs once"),
                ("dead", "service is down"),
                ("crash", "a later node crashes"),
                ("none", "nothing"),
            ],
        )
    ],
    tries=[
        Try(
            "Shaky network",
            "A-100",
            "Three attempts in Steps, with a growing pause. No other node notices.",
        ),
        Try(
            "A hanging service",
            "A-101",
            "After 1.5 s NodeTimeoutError cancels the attempt, and the retry works.",
            {"trouble": "slow"},
        ),
        Try(
            "Service is down",
            "A-102",
            "After three attempts the error handler takes over and releases the stock.",
            {"trouble": "dead"},
        ),
        Try(
            "Crash, then continue",
            "A-103",
            "`print_label` fails but `send_receipt` was saved. Press Continue: no second receipt.",
            {"trouble": "crash"},
        ),
    ],
)
