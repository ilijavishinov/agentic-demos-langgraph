"""Workflow patterns: routing, prompt chaining, and a critic that sends work back."""

from typing import Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.managed import RemainingSteps
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach
from langgraph_lab.models import structured


class Route(BaseModel):
    """Which kind of text the person wants."""

    kind: Literal["email", "post"]
    topic: str = Field(description="What the text is about, in a few words")


class Critique(BaseModel):
    score: int = Field(description="1 to 10. 8 or more means ready to send.")
    advice: str = Field(description="The one change that would help most")


class State(TypedDict):
    request: str
    kind: NotRequired[str]
    topic: NotRequired[str]
    outline: NotRequired[str]
    draft: NotRequired[str]
    score: NotRequired[int]
    advice: NotRequired[str]
    rounds: NotRequired[int]
    remaining_steps: RemainingSteps  # Filled in by LangGraph: super-steps left before the limit.


def build(setup: Setup) -> Built:
    router = structured(setup.model(play_router), Route)
    critic = structured(setup.model(play_critic), Critique)
    writer = setup.model(play_writer)
    good_enough = int(setup.options["bar"])

    async def classify(state: State) -> dict:
        choice = await router.ainvoke(f"Classify this writing request:\n{state['request']}")
        # A new request on the same thread must not inherit the last draft.
        return {"kind": choice.kind, "topic": choice.topic, "rounds": 0, "advice": "", "draft": ""}

    async def outline_email(state: State) -> dict:
        reply = await writer.ainvoke(f"OUTLINE of a short email about: {state['request']}")
        return {"outline": reply.text}

    async def outline_post(state: State) -> dict:
        reply = await writer.ainvoke(f"OUTLINE of a short social media post: {state['request']}")
        return {"outline": reply.text}

    async def write(state: State) -> dict:
        prompt = f"DRAFT a {state['kind']} of at most 80 words.\nOutline: {state['outline']}"
        if state["advice"]:
            prompt += f"\nLast draft: {state['draft']}\nImprove it: {state['advice']}"
        reply = await writer.ainvoke(prompt)
        return {"draft": reply.text, "rounds": state["rounds"] + 1}

    async def criticise(state: State) -> dict:
        prompt = f"Round {state['rounds']}. Judge this {state['kind']}:\n{state['draft']}"
        verdict = await critic.ainvoke(prompt)
        return {"score": verdict.score, "advice": verdict.advice}

    def good(state: State) -> Literal["write", "__end__"]:
        if state["score"] >= good_enough:
            return END
        if state["remaining_steps"] <= 4:
            teach(
                "Few super-steps are left, so the loop stops with the best draft.",
                "recursion-limit",
            )
            return END
        return "write"

    graph = StateGraph(State)
    for node in (classify, outline_email, outline_post, write, criticise):
        graph.add_node(node)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges(
        "classify", lambda state: state["kind"], {"email": "outline_email", "post": "outline_post"}
    )
    graph.add_edge("outline_email", "write")
    graph.add_edge("outline_post", "write")
    graph.add_edge("write", "criticise")
    graph.add_conditional_edges("criticise", good)
    return Built(graph.compile(checkpointer=setup.checkpointer))


def play_router(messages: list) -> Route:
    text = messages[-1].text.split("\n", 1)[1]
    kind = "email" if any(w in text.lower() for w in ("mail", "boss", "client")) else "post"
    return Route(kind=kind, topic=text[:60])


def play_writer(messages: list) -> str:
    prompt = messages[-1].text
    if prompt.startswith("OUTLINE"):
        return "1. Say what happened. 2. Say what it means for the reader. 3. Ask for one thing."
    if "Improve it" not in prompt:
        return "Hi all, there is some news and we would like to share it with everybody soon."
    if "date" in prompt.split("Improve it")[1]:
        return "Hi all, the release moves to 14 January. Nothing changes in your plans until then. Some feedback would be nice."
    return "Hi all, the release moves to 14 January. Nothing changes for you until then. Please confirm by Friday that the new date works."


def play_critic(messages: list) -> Critique:
    draft = messages[-1].text
    if "14 January" not in draft:
        return Critique(score=4, advice="Say what the news is, with a date.")
    if "confirm" not in draft:
        return Critique(score=6, advice="End with one clear request.")
    return Critique(score=9, advice="Ready to send.")


LAB = Lab(
    id="workflows",
    title="Router and critic loop",
    group="Foundations",
    summary="Code fixes the path: classify, outline, write, then loop until a critic is satisfied.",
    concepts=[
        "workflow-vs-agent",
        "conditional-edge",
        "structured-output",
        "prompt-chaining",
        "routing",
        "evaluator-optimizer",
        "recursion-limit",
    ],
    build=build,
    to_input=lambda text: {"request": text},
    answer=lambda v: (
        f"{v.get('draft', '')}\n\n*Score {v.get('score')} after {v.get('rounds')} rounds.*"
    ),
    placeholder="Ask for an email or a post",
    recursion_limit=lambda options: 14,
    options=[
        Option("bar", "Score to pass", [("8", "8 of 10"), ("5", "5 (easy)"), ("11", "11 (never)")])
    ],
    tries=[
        Try(
            "Write an email",
            "An email to a client: the release is two weeks late",
            "The router takes the email branch. `write` and `criticise` loop three times.",
        ),
        Try(
            "Take the other branch",
            "A LinkedIn post about our release",
            "Same graph, other branch: only `outline_post` runs.",
        ),
        Try(
            "A bar nobody can reach",
            "An email to a client: the release is two weeks late",
            "`RemainingSteps` lets the loop end politely instead of failing at the limit.",
            {"bar": "11"},
        ),
    ],
)
