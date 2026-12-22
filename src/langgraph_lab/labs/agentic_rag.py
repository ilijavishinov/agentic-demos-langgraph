"""Retrieval that checks its own results and searches again with better words."""

from typing import Any, Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from langgraph_lab import library
from langgraph_lab.core import Built, Lab, Setup, Try, teach, work
from langgraph_lab.models import structured

MAX_SEARCHES = 3


class Decision(BaseModel):
    needs_search: bool = Field(description="False for greetings and small talk")


class Grade(BaseModel):
    relevant: bool = Field(description="True if the documents can answer the question")
    why: str = Field(description="One short sentence")


class State(TypedDict):
    question: str
    query: NotRequired[str]
    needs_search: NotRequired[bool]
    documents: NotRequired[list[dict[str, Any]]]
    relevant: NotRequired[bool]
    searches: NotRequired[int]
    answer: NotRequired[str]


def build(setup: Setup) -> Built:
    decider = structured(setup.model(play_decider), Decision)
    grader = structured(setup.model(play_grader), Grade)
    writer = setup.model(play_writer)

    async def decide(state: State) -> dict:
        prompt = f"Does this need a search in LangGraph notes?\n{state['question']}"
        found = await decider.ainvoke(prompt)
        return {
            "needs_search": found.needs_search,
            "query": state["question"],
            "documents": [],
            "searches": 0,
        }

    async def retrieve(state: State) -> dict:
        await work(0.5)
        return {
            "documents": library.search(state["query"], limit=3),
            "searches": state["searches"] + 1,
        }

    async def grade(state: State) -> dict:
        documents = "\n".join(
            f"[{d['score']}] {d['title']}: {d['text']}" for d in state["documents"]
        )
        prompt = f"QUESTION: {state['question']}\nQUERY: {state['query']}\nDOCUMENTS:\n{documents}"
        verdict = await grader.ainvoke(prompt)
        teach(f"Grade: {'good' if verdict.relevant else 'not good'}. {verdict.why}", "rag")
        return {"relevant": verdict.relevant}

    def next_step(state: State) -> Literal["answer", "rewrite", "give_up"]:
        if state["relevant"]:
            return "answer"
        return "rewrite" if state["searches"] < MAX_SEARCHES else "give_up"

    async def rewrite(state: State) -> dict:
        reply = await writer.ainvoke(
            "REWRITE this as a search query with the technical terms of LangGraph. "
            f"Reply with the query only. Last query: {state['query']}\n{state['question']}"
        )
        return {"query": reply.text.strip()}

    async def answer(state: State) -> dict:
        documents = "\n".join(f"- {d['title']}: {d['text']}" for d in state["documents"])
        prompt = (
            "ANSWER from these notes only and name the notes you used."
            f"\nQuestion: {state['question']}\n{documents}"
        )
        return {"answer": (await writer.ainvoke(prompt)).text}

    async def give_up(state: State) -> dict:
        return {"answer": f"The notes do not answer this. I searched {state['searches']} times."}

    async def small_talk(state: State) -> dict:
        return {"answer": (await writer.ainvoke(f"CHAT: {state['question']}")).text}

    graph = StateGraph(State)
    for node in (decide, retrieve, grade, rewrite, answer, give_up, small_talk):
        graph.add_node(node)
    graph.add_edge(START, "decide")
    graph.add_conditional_edges(
        "decide", lambda s: s["needs_search"], {True: "retrieve", False: "small_talk"}
    )
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges("grade", next_step)
    graph.add_edge("rewrite", "retrieve")
    for last in ("answer", "give_up", "small_talk"):
        graph.add_edge(last, END)
    return Built(graph.compile(checkpointer=setup.checkpointer))


# Everyday words and what the notes call them. A real model knows this by itself.
JARGON = {
    "pause": "interrupt",
    "person": "human interrupt",
    "ask me": "interrupt",
    "undo": "error handler",
    "go back": "replay fork",
    "forget": "short-term memory",
    "same time": "parallel",
    "remember": "long-term memory store",
}


def play_decider(messages: list) -> Decision:
    question = messages[-1].text.split("\n", 1)[1].lower()
    return Decision(needs_search=len(question.split()) > 3)


def play_grader(messages: list) -> Grade:
    scores = [
        float(line[1:].split("]")[0]) for line in messages[-1].text.splitlines() if line[:1] == "["
    ]
    best = max(scores, default=0)
    if best >= 0.4:
        return Grade(relevant=True, why=f"The best note covers the query (score {best}).")
    return Grade(relevant=False, why=f"The best score is only {best}.")


def play_writer(messages: list) -> str:
    prompt = messages[-1].text
    if prompt.startswith("CHAT"):
        return "Hello! Ask me something about LangGraph, and I will look it up in the notes."
    if prompt.startswith("REWRITE"):
        question = prompt.split("\n", 1)[1].lower()
        terms = [term for word, term in JARGON.items() if word in question]
        return " ".join(terms) or question.rstrip("?")
    first = prompt.splitlines()[2]
    title, text = first[2:].split(": ", 1)
    return f"{text}\n\nSource: note “{title}”."


LAB = Lab(
    id="agentic-rag",
    title="Agentic RAG",
    group="Agent systems",
    summary="Search, judge what came back, rewrite the query if it does not fit, then answer.",
    concepts=["rag", "structured-output", "conditional-edge", "recursion-limit"],
    build=build,
    to_input=lambda text: {"question": text},
    answer=lambda values: values.get("answer", ""),
    placeholder="Ask about LangGraph",
    tries=[
        Try(
            "Found at once",
            "What does a reducer do?",
            "One search, a good grade, an answer with its source.",
        ),
        Try(
            "Needs better words",
            "How can I pause until my boss looks at it?",
            "The notes say interrupt, not pause. The grade is bad, `rewrite` fixes the query.",
        ),
        Try(
            "Not in the notes",
            "Which restaurant has the best pizza in Naples?",
            "Three searches, then an honest answer instead of an invented one.",
        ),
        Try("No search needed", "Hello there", "`decide` skips retrieval completely."),
    ],
)
