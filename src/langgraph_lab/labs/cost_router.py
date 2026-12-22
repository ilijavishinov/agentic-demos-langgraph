"""Answers most questions cheaply: from a cache, with a small model, and only then with a big one."""

import operator
import re
import uuid
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langgraph.cache.memory import InMemoryCache
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.types import CachePolicy, Command, RetryPolicy

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach

# US dollars for a million tokens, (input, output), as listed on 10 December 2026.
PRICES = {"small": (0.10, 0.50), "big": (4.00, 20.00)}
SAVED = "I cannot reach the big model now. This is the short answer of the small one:\n\n"


# Outside of `build`, because each choice of options gets its own graph and all should share it.
# Simulated answers must never reach a live run, so each mode has its own.
CACHES = {False: InMemoryCache(), True: InMemoryCache()}


class State(TypedDict):
    question: str
    spent: Annotated[float, operator.add]  # Dollars on this thread, over all messages.
    answer: NotRequired[str]
    sure: NotRequired[bool]
    source: NotRequired[str]
    request: NotRequired[str]  # Id of this run.
    bill: NotRequired[dict[str, Any]]  # What the small model cost, and in which run.


def normal_form(state: State) -> str:
    """The cache key: "What is RAG?" and "what is rag" are the same question.

    `get`, because LangGraph also calls this with an empty state when it draws the graph.
    """
    return " ".join(re.findall(r"\w+", state.get("question", "").lower()))


def price(kind: str, usage: dict[str, Any] | None) -> float:
    usage = usage or {}
    cost_in, cost_out = PRICES[kind]
    tokens = (usage.get("input_tokens", 0), usage.get("output_tokens", 0))
    return (tokens[0] * cost_in + tokens[1] * cost_out) / 1_000_000


def build(setup: Setup) -> Built:
    small = setup.model(play_small, small=True)
    big = setup.model(play_big)
    limit = float(setup.options["budget"])
    outage = setup.options["big"] == "down"

    async def check_budget(state: State) -> Command[Literal["small_model", "refuse"]]:
        spent = state.get("spent", 0.0)
        if spent >= limit:
            teach(
                f"Spent ${spent:.5f} of ${limit:.5f}. Code stops here, no model is asked.", "budget"
            )
            return Command(goto="refuse")
        return Command(update={"request": uuid.uuid4().hex}, goto="small_model")

    async def small_model(state: State) -> dict:
        prompt = (
            "Answer in at most two sentences. Start with SURE: or UNSURE: and use UNSURE if the "
            f"question needs several steps of reasoning.\nQUESTION: {state['question']}"
        )
        reply = await small.ainvoke(prompt)
        mark, _, text = reply.text.strip().partition(":")
        return {
            "answer": (text or mark).strip(),
            "sure": mark.strip().upper() == "SURE",
            "source": "small model",
            # Not added to `spent` here: the cache repeats this whole update, also the price.
            "bill": {
                "request": state["request"],
                "price": price("small", reply.usage_metadata),
            },
        }

    async def settle(state: State) -> dict:
        """A bill from another run means that the answer came from the cache, so it was free."""
        if state["bill"]["request"] == state["request"]:
            return {"spent": state["bill"]["price"]}
        return {"source": "cache of the small model"}

    def good_enough(state: State) -> Literal["big_model", "__end__"]:
        return END if state["sure"] else "big_model"

    async def big_model(state: State) -> dict:
        if outage:
            raise ConnectionError("529 overloaded")
        reply = await big.ainvoke(
            f"Think it through and answer briefly.\nQUESTION: {state['question']}"
        )
        cost = price("big", reply.usage_metadata)
        return {"answer": reply.text, "source": "big model", "spent": cost}

    def keep_small_answer(state: State, error: NodeError) -> Command[Literal["__end__"]]:
        """Graceful degradation: a weaker answer that says so is better than an error page."""
        update = {"answer": SAVED + state["answer"], "source": "small model, big one is down"}
        return Command(update=update, goto=END)

    async def refuse(state: State) -> dict:
        text = "The budget of this conversation is used up. Please start a new one."
        return {"answer": text, "source": "budget limit"}

    graph = StateGraph(State)
    graph.add_node(check_budget)
    # The cache belongs to the node, not to the thread. Another person gets the saved answer too,
    # so never cache a node whose result depends on who asks.
    graph.add_node(small_model, cache_policy=CachePolicy(key_func=normal_form, ttl=600))
    graph.add_node(settle)
    graph.add_node(
        big_model,
        retry_policy=RetryPolicy(max_attempts=2, initial_interval=0.3, retry_on=ConnectionError),
        error_handler=keep_small_answer,
    )
    graph.add_node(refuse)
    graph.add_edge(START, "check_budget")
    graph.add_edge("small_model", "settle")
    graph.add_conditional_edges("settle", good_enough)
    graph.add_edge("big_model", END)
    graph.add_edge("refuse", END)
    return Built(
        graph.compile(checkpointer=setup.checkpointer, cache=CACHES[setup.live]),
        extra_edges=[
            ("big_model", "__error_handler__big_model"),
            ("__error_handler__big_model", END),
        ],
    )


def show(values: dict[str, Any]) -> str:
    return (
        f"{values['answer']}\n\n**Answered by:** {values['source']}. "
        f"**Spent on this thread:** ${values['spent']:.5f}"
    )


# ---------------------------------------------------------------- The simulated model
def play_small(messages: list) -> str:
    question = messages[-1].text.split("QUESTION: ")[1].lower()
    if re.search(r"compare|why|design|plan|how many", question):
        return "UNSURE: It depends on how long the work runs and who waits for it."
    if "checkpoint" in question:
        return "SURE: A checkpoint is the saved state of a graph after one super-step."
    return "SURE: A reducer is a function that merges an update into a key of the state."


def play_big(messages: list) -> str:
    if "reducer" in messages[-1].text:
        return (
            "Nodes can run at the same time and write the same key. Without a reducer nobody knows "
            "which value counts, so LangGraph stops with an error. The reducer joins them."
        )
    return (
        "Compare them by three points. Who waits: a person needs an answer in seconds, a queue does "
        "not. How long it runs: more than a minute belongs in a background job. What a failure "
        "costs: long work needs checkpoints, so that it can go on instead of starting again. "
        "For a chat I would stream directly, for reports I would use a queue with a checkpointer."
    )


LAB = Lab(
    id="cost-router",
    title="Cost control",
    group="Quality, safety and cost",
    summary="A cache, a small model, a big model, and a budget. Each question takes the cheapest way.",
    concepts=["model-routing", "node-cache", "fallback-model", "budget", "retry", "error-handler"],
    build=build,
    to_input=lambda text: {"question": text, "spent": 0.0},
    answer=show,
    placeholder="An easy or a hard question",
    options=[
        Option("big", "Big model", [("up", "works"), ("down", "is down")]),
        Option("budget", "Budget", [("0.05", "$0.05"), ("0.00001", "$0.00001 (tiny)")]),
    ],
    tries=[
        Try(
            "1. An easy question",
            "What is a checkpoint?",
            "The small model is sure, so the big one is never asked.",
        ),
        Try(
            "2. The same in other letters",
            "what is a CHECKPOINT",
            "A new thread. `small_model` does not run, the node cache answers.",
        ),
        Try(
            "3. A hard question",
            "Compare a background job with streaming for a long agent",
            "The small model says that it is unsure. Look at the price of the second call.",
        ),
        Try(
            "4. The big model is down",
            "Compare a background job with streaming for a long agent",
            "Two attempts, then the error handler keeps the answer of the small model.",
            {"big": "down"},
        ),
        Try(
            "5. Use up the budget",
            "Why does a graph need a reducer?",
            "The first message is answered and costs more than the budget. Go on with 6.",
            {"budget": "0.00001"},
        ),
        Try(
            "6. Ask once more",
            "What is a reducer?",
            "`check_budget` reads `spent` from the state of this thread and stops.",
            {"budget": "0.00001"},
            same_thread=True,
        ),
    ],
)
