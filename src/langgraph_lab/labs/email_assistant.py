"""An assistant that wakes up when a mail arrives, and learns from your corrections."""

import re
from typing import Any, Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Context, Lab, Setup, Try, teach, work
from langgraph_lab.models import structured


class Triage(BaseModel):
    action: Literal["ignore", "notify", "answer"] = Field(
        description="ignore: advertising. notify: the person must know or act alone. "
        "answer: somebody waits for a reply."
    )
    question: str = Field(
        description="A question for the person if only they know the answer, such as whether they "
        "have time. Empty if nothing is missing."
    )
    why: str = Field(description="One short sentence")


class Lesson(BaseModel):
    rule: str = Field(
        description="One general rule for future replies, taken from the correction. "
        "Empty if the correction only concerns this one mail."
    )


class State(TypedDict):
    mail: str
    rules: NotRequired[list[str]]
    action: NotRequired[str]
    question: NotRequired[str]
    why: NotRequired[str]
    fact: NotRequired[str]
    draft: NotRequired[str]
    sent: NotRequired[str]
    outcome: NotRequired[str]


def build(setup: Setup) -> Built:
    sorter = structured(setup.model(play_sorter), Triage)
    writer = setup.model(play_writer)
    learner = structured(setup.model(play_learner), Lesson)

    async def load_rules(state: State, runtime: Runtime[Context]) -> dict:
        """Procedural memory: not facts about the person, but how to work for them."""
        found = await runtime.store.asearch((runtime.context.user_id, "mail rules"), limit=10)
        return {"rules": [i.value["text"] for i in found], "fact": "", "draft": "", "sent": ""}

    async def triage(
        state: State,
    ) -> Command[Literal["ignore", "notify", "ask", "write"]]:
        found = await sorter.ainvoke(f"Sort this mail for a busy person:\n{state['mail']}")
        target = found.action
        if target == "answer":
            target = "ask" if found.question else "write"
        update = {"action": found.action, "question": found.question, "why": found.why}
        return Command(update=update, goto=target)

    async def ignore(state: State) -> dict:
        return {"outcome": f"Ignored. {state['why']}"}

    async def notify(state: State) -> dict:
        """Tells you, but does not wait. An assistant that always asks is only more work."""
        return {"outcome": f"For your attention: {state['why']} I did nothing else."}

    async def ask(state: State) -> dict:
        reply = interrupt(
            {
                "question": state["question"],
                "details": {"mail": state["mail"]},
                "actions": ["edit"],
                "editable": {"answer": ""},
            }
        )
        return {"fact": str(reply.get("answer", ""))}

    async def write(state: State, runtime: Runtime[Context]) -> dict:
        rules = "\n".join(f"- {rule}" for rule in state["rules"]) or "- none yet"
        prompt = f"WRITE a reply to this mail for {runtime.context.user_id.title()}. "
        prompt += f"Return only its text:\n{state['mail']}\n\nWhat the person says: "
        prompt += f"{state['fact'] or 'nothing'}\nRules from earlier corrections:\n{rules}"
        return {"draft": (await writer.ainvoke(prompt)).text}

    async def review(state: State) -> Command[Literal["send", "learn", "__end__"]]:
        reply = interrupt(
            {
                "question": "Send this reply?",
                "actions": ["approve", "edit", "reject"],
                "editable": {"reply": state["draft"]},
            }
        )
        if reply["action"] == "reject":
            return Command(update={"outcome": "Not sent."}, goto=END)
        if reply["action"] == "edit" and reply["reply"].strip() != state["draft"].strip():
            # Both run in the next super-step. Learning does not delay the mail.
            return Command(update={"sent": reply["reply"]}, goto=["send", "learn"])
        return Command(update={"sent": state["draft"]}, goto="send")

    async def send(state: State) -> dict:
        await work(0.4)
        return {"outcome": f"Sent:\n\n{state['sent']}"}

    async def learn(state: State, runtime: Runtime[Context]) -> dict:
        prompt = f"DRAFT:\n{state['draft']}\n\nCORRECTED BY THE PERSON:\n{state['sent']}"
        rule = (await learner.ainvoke(prompt)).rule
        if rule:
            teach(f"New rule: {rule}", "procedural-memory")
            key = re.sub(r"\W+", "-", rule.lower())[:50]
            space = (runtime.context.user_id, "mail rules")
            await runtime.store.aput(space, key, {"text": rule})
        return {}

    graph = StateGraph(State, context_schema=Context)
    for node in (load_rules, triage, ignore, notify, ask, write, review, send, learn):
        graph.add_node(node)
    graph.add_edge(START, "load_rules")
    graph.add_edge("load_rules", "triage")
    graph.add_edge("ask", "write")
    graph.add_edge("write", "review")
    for last in ("ignore", "notify", "send", "learn"):
        graph.add_edge(last, END)
    return Built(graph.compile(checkpointer=setup.checkpointer, store=setup.store))


# ---------------------------------------------------------------- The simulated model
def play_sorter(messages: list) -> Triage:
    mail = messages[-1].text.partition("\n")[2].lower()
    if re.search(r"unsubscribe|% off|newsletter|sale ends", mail):
        return Triage(action="ignore", question="", why="It is advertising.")
    if re.search(r"expires|outage|suspended|contract to sign", mail):
        return Triage(action="notify", question="", why="A certificate or contract needs you.")
    if re.search(r"do you have time|can you come|are you free|join us", mail):
        return Triage(action="answer", question="Do you have time?", why="They invite you.")
    return Triage(action="answer", question="", why="Somebody waits for an answer.")


def play_writer(messages: list) -> str:
    prompt = messages[-1].text
    name = re.search(r"From: (\w+)", prompt)
    name = name.group(1) if name else "you"
    fact = re.search(r"What the person says: (.*)", prompt).group(1)
    body = "I will send you the document today."
    if fact != "nothing":
        body = fact[0].upper() + fact[1:].rstrip(".") + "."
    if "short" in prompt.split("Rules from earlier corrections:")[1].lower():
        return f"Hi {name}, {body[0].lower() + body[1:] if not body.startswith('I ') else body}"
    return (
        f"Dear {name},\n\nthank you very much for your message. {body}\n"
        "Please do not hesitate to contact me with further questions.\n\nKind regards"
    )


def play_learner(messages: list) -> Lesson:
    draft, _, corrected = messages[-1].text.partition("CORRECTED BY THE PERSON:\n")
    shorter = len(corrected) < 0.7 * len(draft.removeprefix("DRAFT:\n").strip())
    return Lesson(rule="Write short replies without formal phrases." if shorter else "")


def show(values: dict[str, Any]) -> str:
    return values.get("outcome", "")


LAB = Lab(
    id="email-assistant",
    title="Email assistant that learns",
    group="Use cases",
    summary="A mail arrives and starts the agent. It bothers you only when needed, and learns.",
    concepts=[
        "ambient-agent",
        "notify-question-review",
        "procedural-memory",
        "interrupt",
        "command",
        "store",
        "routing",
    ],
    build=build,
    to_input=lambda text: {"mail": text},
    answer=show,
    placeholder="From: Name. Then the text of a mail",
    uses_context=True,
    tries=[
        Try(
            "1. Advertising",
            "From: MegaShop. Everything 40% off! Unsubscribe here.",
            "`ignore`: it does not disturb you, but the trace shows why.",
        ),
        Try(
            "2. You should know",
            "From: Hosting. Your certificate expires in 3 days.",
            "`notify`: it tells you and does not wait for an answer.",
        ),
        Try(
            "3. Only you know",
            "From: Ines. Do you have time for lunch on Thursday?",
            "`ask` puts a question to you. It does not guess your calendar.",
        ),
        Try(
            "4. Correct the draft",
            "From: Jonas. Could you send me the invoice from March?",
            "Make the reply much shorter and send it. `learn` turns your edit into a rule.",
        ),
        Try(
            "5. It has learned",
            "From: Marko. Could you send me the new price list?",
            "A new thread, but the draft is short now. The rule comes from the store.",
        ),
    ],
)
