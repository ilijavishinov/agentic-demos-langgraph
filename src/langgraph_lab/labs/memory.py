"""Short-term memory (the state of one thread) beside long-term memory (the store)."""

import re
from typing import Literal, NotRequired

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Context, Lab, Option, Setup, Try, teach
from langgraph_lab.models import structured


class State(MessagesState):
    recalled: NotRequired[list[str]]
    summary: NotRequired[str]


class Fact(BaseModel):
    key: str = Field(description="Stable name such as 'name', 'city', 'likes'. Same key = replace.")
    text: str = Field(description="The fact as a short sentence about the person")


class Facts(BaseModel):
    facts: list[Fact] = Field(description="Lasting facts the person just stated. Often empty.")


def build(setup: Setup) -> Built:
    chat_model = setup.model(play_chat)
    extractor = structured(setup.model(play_extractor), Facts)
    keep = int(setup.options["keep"])

    async def recall(state: State, runtime: Runtime[Context]) -> dict:
        """Long-term memory: search what we know about this person, from any thread."""
        namespace = (runtime.context.user_id, "facts")
        found = await runtime.store.asearch(namespace, query=state["messages"][-1].text, limit=3)
        return {"recalled": [item.value["text"] for item in found]}

    async def chat(state: State) -> dict:
        system = "You are a friendly assistant. Answer in one or two sentences."
        if state["recalled"]:
            system += "\nWhat you know about this person:\n- " + "\n- ".join(state["recalled"])
        if state.get("summary"):
            system += f"\nEarlier in this conversation: {state['summary']}"
        # Short-term memory: the earlier messages are already in the state of this thread.
        reply = await chat_model.ainvoke([SystemMessage(system), *state["messages"]])
        return {"messages": [reply]}

    async def remember(state: State, runtime: Runtime[Context]) -> dict:
        """Writes to the store. The next thread of the same person will find it."""
        said = state["messages"][-2].text
        found = await extractor.ainvoke(f"Which lasting facts does this message state?\n{said}")
        for fact in found.facts:
            await runtime.store.aput(
                (runtime.context.user_id, "facts"), fact.key, {"text": fact.text}
            )
        return {}

    def too_long(state: State) -> Literal["summarise", "__end__"]:
        return "summarise" if len(state["messages"]) > keep else END

    async def summarise(state: State) -> dict:
        """Keeps the prompt small: older messages become a summary and leave the state."""
        old = state["messages"][:-2]
        lines = "\n".join(f"{m.type}: {m.text}" for m in old)
        prompt = f"SUMMARISE in two sentences. So far: {state.get('summary', '')}\n{lines}"
        summary = await chat_model.ainvoke(prompt)
        teach("RemoveMessage tells the message reducer to delete by id.", "message-trimming")
        return {"summary": summary.text, "messages": [RemoveMessage(id=m.id) for m in old]}

    graph = StateGraph(State, context_schema=Context)
    for node in (recall, chat, remember, summarise):
        graph.add_node(node)
    graph.add_edge(START, "recall")
    graph.add_edge("recall", "chat")
    graph.add_edge("chat", "remember")
    graph.add_conditional_edges("remember", too_long)
    graph.add_edge("summarise", END)
    # Both memories are given at compile time. Nodes stay the same with another database.
    return Built(graph.compile(checkpointer=setup.checkpointer, store=setup.store))


PATTERNS = [
    ("name", r"my name is (\w+)|i am called (\w+)", "The person is called {}."),
    ("city", r"i live in (\w+)", "The person lives in {}."),
    ("likes", r"i (?:like|love) ([\w ]+)", "The person likes {}."),
    ("diet", r"i am (vegetarian|vegan)", "The person is {}, which matters for food."),
]


def play_extractor(messages: list) -> Facts:
    said = messages[-1].text.split("\n", 1)[1]
    facts = []
    for key, pattern, text in PATTERNS:
        if match := re.search(pattern, said, re.IGNORECASE):
            facts.append(
                Fact(key=key, text=text.format(next(g for g in match.groups() if g).strip()))
            )
    return Facts(facts=facts)


def play_chat(messages: list) -> str:
    last = messages[-1].text
    if last.startswith("SUMMARISE"):
        said = re.findall(r"^human: (.+)$", last, re.MULTILINE)
        before = re.search(r"So far: (.*)", last).group(1)
        return (before + " The person said: " + " / ".join(said)).strip()
    system = messages[0].text
    known = re.findall(r"^- (.+)$", system, re.MULTILINE)
    earlier = [m.text for m in messages[1:-1] if isinstance(m, HumanMessage)]
    question = last.lower()
    if "my name" in question and "?" in question:
        for source, where in ((known, "long-term memory"), (earlier, "this conversation")):
            for text in source:
                if match := re.search(r"called (\w+)|name is (\w+)", text, re.IGNORECASE):
                    return f"You are {match.group(1) or match.group(2)}. I know that from {where}."
        return "I do not know your name yet."
    if "what do you know" in question or "remember" in question:
        return (
            ("From long-term memory: " + " ".join(known))
            if known
            else "I know nothing about you yet."
        )
    if "first" in question and "?" in question:
        if earlier:
            return f"The oldest message I still see is: “{earlier[0]}”."
        return "I see no earlier message in this thread."
    if any(p for _, p, _ in PATTERNS if re.search(p, last, re.IGNORECASE)):
        return "Good to know. I will remember that."
    if known:
        return f"Sure. I keep in mind: {known[0]}"
    return "Sure. Tell me more."


LAB = Lab(
    id="memory",
    title="Short-term and long-term memory",
    group="Memory and persistence",
    summary="A thread remembers this conversation. The store remembers the person across threads.",
    concepts=[
        "short-term-memory",
        "long-term-memory",
        "thread",
        "checkpointer",
        "store",
        "namespace",
        "semantic-search",
        "message-trimming",
        "runtime-context",
    ],
    build=build,
    to_input=lambda text: {"messages": [HumanMessage(text)]},
    answer=lambda values: next(
        (m.text for m in reversed(values["messages"]) if isinstance(m, AIMessage)), ""
    ),
    placeholder="Tell it something about you",
    uses_context=True,
    options=[Option("keep", "Summarise after", [("6", "6 messages"), ("2", "2 messages")])],
    tries=[
        Try(
            "1. Introduce yourself",
            "My name is Ana and I live in Skopje",
            "`remember` writes two items to the store. See the right side of Memory.",
        ),
        Try(
            "2. Ask in the same thread",
            "What is my name?",
            "Both memories know the answer now. The state also holds the earlier messages.",
            same_thread=True,
        ),
        Try(
            "3. Ask in a new thread",
            "What is my name?",
            "Short-term memory is empty, the store still knows. Now switch the user and ask again.",
        ),
        Try(
            "4. A very short memory",
            "I want to tell you about hiking",
            "The limit is two messages now. Go on with 5 and 6.",
            {"keep": "2"},
        ),
        Try(
            "5. Say something else",
            "The weather is nice today",
            "Four messages are too many: `summarise` runs, and RemoveMessage deletes the old ones.",
            {"keep": "2"},
            same_thread=True,
        ),
        Try(
            "6. Ask for the start",
            "What was the first thing I said?",
            "The oldest message is gone. Only `summary` in the state still knows about hiking.",
            {"keep": "2"},
            same_thread=True,
        ),
    ],
)
