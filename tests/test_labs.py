"""Each test checks something that a lab or a note tells the reader."""

import operator
from typing import Annotated, TypedDict

import pytest
from conftest import notes, started
from langgraph.graph import END, START, StateGraph

from langgraph_lab.labs import LABS


def end(events):
    return events[-1]


def results(events, name):
    return [e["result"] for e in events if e["type"] == "task_end" and e["name"] == name]


def approve(events):
    return {i["id"]: {"action": "approve"} for i in end(events)["interrupts"]}


EXPECTED = {
    ("state-reducers", 1): "error",
    ("agent-loop", 3): "error",
    ("fault-tolerance", 3): "error",
    ("research", 0): "waiting",
    ("nl2sql", 5): "waiting",
    ("human-in-the-loop", 0): "waiting",
    ("human-in-the-loop", 1): "waiting",
    ("human-in-the-loop", 2): "waiting",
    ("functional-api", 0): "waiting",
    ("functional-api", 1): "waiting",
    ("middleware", 1): "waiting",
    ("email-assistant", 2): "waiting",
    ("email-assistant", 3): "waiting",
    ("email-assistant", 4): "waiting",
    ("incident", 0): "waiting",
    ("incident", 1): "waiting",
    ("incident", 2): "waiting",
    ("mcp", 3): "waiting",
}


@pytest.mark.parametrize("lab", LABS)
def test_every_experiment_ends_as_described(page, lab):
    for index, t in enumerate(LABS[lab].tries):
        if not t.text:
            continue
        run = page.again if t.same_thread else page.run
        events = run(lab, t.text, options=t.options)
        assert end(events)["status"] == EXPECTED.get((lab, index), "done"), t.label
        while end(events)["status"] == "waiting":
            events = page.again(lab, kind="resume", answers=approve(events), options=t.options)
        assert page.state()["checkpoints"]


def test_reducer_joins_and_its_absence_is_an_error(page):
    page.run("state-reducers", "Add a login form with a loop")
    assert len(page.state()["values"]["notes"]) == 3
    page.again("state-reducers", "Rename a variable")
    assert len(page.state()["values"]["notes"]) == 6
    assert page.state()["values"]["risk"] == 3
    events = page.run("state-reducers", "x", options={"reducer": "none"})
    assert end(events)["error"]["type"] == "InvalidUpdateError"


def test_join_waits_only_with_the_list_form():
    """The note says that two separate edges run the join node twice."""

    class S(TypedDict):
        log: Annotated[list[str], operator.add]

    def build(as_list):
        graph = StateGraph(S)
        for name in ("short", "long", "longer", "join"):
            graph.add_node(name, lambda state, name=name: {"log": [name]})
        graph.add_edge(START, "short")
        graph.add_edge(START, "long")
        graph.add_edge("long", "longer")
        if as_list:
            graph.add_edge(["short", "longer"], "join")
        else:
            graph.add_edge("short", "join")
            graph.add_edge("longer", "join")
        graph.add_edge("join", END)
        return graph.compile().invoke({"log": []})["log"].count("join")

    assert build(as_list=True) == 1
    assert build(as_list=False) == 2


def test_tools_run_in_parallel_and_errors_go_to_the_model(page):
    tries = LABS["agent-loop"].tries
    events = page.run("agent-loop", tries[0].text)
    kinds = [e["type"] for e in events if e["type"].startswith("tool_")]
    assert kinds[:2] == ["tool_start", "tool_start"]
    events = page.run("agent-loop", tries[1].text)
    assert [bool(e["error"]) for e in events if e["type"] == "tool_end"] == [True, False]


def test_critic_loop_stops_before_the_limit(page):
    events = page.run("workflows", "An email about the release", options={"bar": "11"})
    assert end(events)["status"] == "done"
    assert "Few super-steps are left" in notes(events)


def test_long_term_memory_outlives_the_thread_and_is_private(page):
    page.run("memory", "My name is Ana and I live in Skopje")
    assert "Ana" in end(page.run("memory", "What is my name?"))["answer"]
    assert "Ana" not in end(page.run("memory", "What is my name?", user="marko"))["answer"]


def test_summary_replaces_old_messages(page):
    options = {"keep": "2"}
    page.run("memory", "I want to tell you about hiking", options=options)
    page.again("memory", "The weather is nice today", options=options)
    values = page.state()["values"]
    assert len(values["messages"]) == 2
    assert values["summary"]


@pytest.mark.parametrize(("mail", "sent"), [("before", 2), ("after", 1)])
def test_code_before_an_interrupt_runs_twice(page, mail, sent):
    text = LABS["human-in-the-loop"].tries[0].text
    events = page.run("human-in-the-loop", text, options={"mail": mail})
    page.again("human-in-the-loop", kind="resume", answers=approve(events), options={"mail": mail})
    assert page.state()["values"]["mails_sent"] == sent


def test_interrupts_are_answered_one_by_one(page):
    lab = LABS["human-in-the-loop"]
    events = page.run(lab.id, lab.tries[2].text)
    first, second = end(events)["interrupts"]
    events = page.again(lab.id, kind="resume", answers={first["id"]: {"action": "approve"}})
    assert [i["id"] for i in end(events)["interrupts"]] == [second["id"]]
    events = page.again(
        lab.id, kind="resume", answers={second["id"]: {"action": "edit", "amount": 5}}
    )
    assert end(events)["status"] == "done"
    assert any("5.00" in d for d in page.state()["values"]["decisions"])


def test_replay_runs_later_nodes_only_and_fork_changes_them(page):
    first = end(page.run("time-travel", "developers"))["answer"]
    at_outline = next(c for c in page.state()["checkpoints"] if c["next"] == ["outline"])
    events = page.again("time-travel", kind="replay", checkpoint=at_outline["id"])
    assert started(events) == ["outline", "write"]
    assert end(events)["answer"] == first
    events = page.again(
        "time-travel", kind="fork", checkpoint=at_outline["id"], values={"topic": "a talking cat"}
    )
    assert started(events) == ["outline", "write"]
    assert "a talking cat" in end(events)["answer"]
    assert at_outline["id"] in {c["id"] for c in page.state()["checkpoints"]}


def test_continue_does_not_repeat_finished_work(page):
    options = {"trouble": "crash"}
    page.run("fault-tolerance", "A-1", options=options)
    events = page.again("fault-tolerance", kind="continue", options=options)
    reused = {e["name"]: e["reused"] for e in events if e["type"] == "task_start"}
    assert reused == {"send_receipt": True, "print_label": False, "finish": False}
    assert page.state()["values"]["receipt"] == "mailed 1x"


def test_error_handler_undoes_the_first_step(page):
    page.run("fault-tolerance", "A-2", options={"trouble": "dead"})
    values = page.state()["values"]
    assert values["stock"] == "released"
    assert values["payment"].startswith("failed")


@pytest.mark.parametrize(("memory", "count"), [("call", 1), ("thread", 2), ("none", 1)])
def test_subgraph_memory(page, memory, count):
    for text in ("One?", "Two?"):
        events = page.again if hasattr(page, "thread") else page.run
        last = events("subgraphs", text, options={"memory": memory})
    assert f"I remember {count} question" in end(last)["answer"]


def test_shared_list_is_duplicated(page):
    page.run("subgraphs", "One?", options={"log": "shared"})
    assert page.state()["values"]["log"].count("received") == 2


def test_finished_tasks_are_not_repeated_on_resume(page):
    events = page.run("functional-api", "coffee")
    before = results(events, "look_up")
    events = page.again("functional-api", kind="resume", answers=approve(events))
    assert not [r for r in results(events, "compose") if r["result"] is None]
    facts = end(events)["answer"]
    assert "coffee" in facts
    assert len(before) == 2
    calls = [e for e in events if e["type"] == "llm_start"]
    assert calls == []


def test_the_model_never_sees_the_mail_address(page):
    events = page.run("middleware", LABS["middleware"].tries[0].text)
    seen = [m["text"] for e in events if e["type"] == "llm_start" for m in e["messages"]]
    assert "REDACTED" in " ".join(seen)
    assert not any("elena@example.com" in text for text in seen)


def test_experts_see_only_their_task(page):
    events = page.run("supervisor", "Plan 3 nights in Lisbon")
    inner = [e for e in events if e["type"] == "task_start" and e["ns"]]
    assert {e["graph"] for e in inner} == {"ask_flight_expert", "ask_hotel_expert"}
    first = next(e for e in inner if e["graph"] == "ask_hotel_expert")
    assert len(first["input"]["messages"]) == 1


def test_handoff_keeps_the_active_agent(page):
    tries = LABS["handoffs"].tries
    assert started(page.run("handoffs", tries[0].text)) == ["reception", "billing"]
    assert started(page.again("handoffs", tries[1].text)) == ["billing"]
    assert started(page.again("handoffs", tries[2].text)) == ["billing", "technical"]


def test_rag_finds_better_words_and_admits_when_it_cannot(page):
    tries = LABS["agentic-rag"].tries
    events = page.run("agentic-rag", tries[1].text)
    assert started(events).count("rewrite") == 1
    assert "Interrupt" in end(events)["answer"]
    events = page.run("agentic-rag", tries[2].text)
    assert started(events).count("retrieve") == 3
    assert "do not answer this" in end(events)["answer"]


def test_research_cites_only_its_own_sources(page):
    options = {"approval": "auto"}
    page.run("research", LABS["research"].tries[1].text, options=options)
    values = page.state()["values"]
    titles = {s["title"] for f in values["findings"] for s in f["sources"]}
    assert titles
    assert all(title in values["report"] for title in titles)
    assert values["round"] == 2


def test_edited_plan_starts_one_researcher_for_each_line(page):
    events = page.run("research", "What is a reducer?")
    [waiting] = end(events)["interrupts"]
    answer = {"action": "edit", "tasks": "Reducer\nStore"}
    events = page.again("research", kind="resume", answers={waiting["id"]: answer})
    first_round = started(events)[: started(events).index("reflect")]
    assert first_round.count("researcher") == 2
