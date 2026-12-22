"""The labs about use cases, orchestration, quality, safety and cost."""

import json
import operator
from pathlib import Path
from typing import Annotated, TypedDict

import pytest
from conftest import notes, started
from langgraph.errors import NodeError
from langgraph.graph import START, StateGraph
from langgraph.types import Command, Send

from langgraph_lab.labs import LABS, code_mode, cost_router, injection, mcp


@pytest.fixture(autouse=True)
def empty_cache():
    cost_router.CACHES[False].clear()


def run_try(page, lab, index, **more):
    t = LABS[lab].tries[index]
    return page.run(lab, t.text, options=t.options, **more)


def answer(page, events, lab, reply, options=None):
    [waiting] = events[-1]["interrupts"]
    return page.again(lab, kind="resume", answers={waiting["id"]: reply}, options=options or {})


# ---------------------------------------------------------------- Email assistant
def test_mail_assistant_disturbs_only_when_needed(page):
    ways = [started(run_try(page, "email-assistant", i))[-1] for i in range(4)]
    assert ways == ["ignore", "notify", "ask", "review"]


def test_mail_assistant_learns_from_a_correction_for_one_person_only(page):
    lab = "email-assistant"
    events = run_try(page, lab, 3)
    answer(page, events, lab, {"action": "edit", "reply": "Hi Jonas, here it is."})
    assert page.state()["values"]["sent"] == "Hi Jonas, here it is."
    draft = run_try(page, lab, 4)[-1]["interrupts"][0]["editable"]["reply"]
    assert "Dear" not in draft
    draft = run_try(page, lab, 4, user="marko")[-1]["interrupts"][0]["editable"]["reply"]
    assert "Dear" in draft


def test_mail_assistant_learns_nothing_from_approval_or_rejection(page):
    lab = "email-assistant"
    events = answer(page, run_try(page, lab, 3), lab, {"action": "approve"})
    assert "learn" not in started(events)
    events = answer(page, run_try(page, lab, 3), lab, {"action": "reject"})
    assert started(events) == ["review"]
    assert events[-1]["answer"] == "Not sent."
    assert page.client.get("/api/memories").json() == []


# ---------------------------------------------------------------- Incident
def test_investigators_run_in_one_step_and_a_second_round_follows(page):
    names = started(run_try(page, "incident", 1))
    assert names.count("weigh") == 2
    assert names.count("investigate") == 5


def test_a_hanging_source_is_reported_and_weigh_runs_once(page):
    events = run_try(page, "incident", 2)
    names = started(events)
    # Up to the end. A second `weigh` would come after the first question.
    events = answer(page, events, "incident", {"action": "approve"}, {"trouble": "hang"})
    names += started(events)
    assert events[-1]["status"] == "done"
    assert names.count("weigh") == 1
    assert names.count("second_source") == 1
    rows = {e["source"]: e["because"] for e in page.state()["values"]["evidence"]}
    assert set(rows) == {"deploys", "database", "status_page"}
    assert "test payment" in rows["status_page"]


@pytest.mark.parametrize(
    ("branch", "defer", "joins"),
    [
        ("longer", False, 2),
        ("longer", True, 1),
        ("handler", False, 1),
        ("handler", True, 1),
        ("send", True, 2),  # If this becomes 1, LangGraph has changed: update the notes.
    ],
)
def test_defer_matters_only_for_branches_with_an_extra_step(branch, defer, joins):
    class S(TypedDict):
        log: Annotated[list[str], operator.add]

    def long(state):
        if branch == "handler":
            raise ValueError
        return Command(goto=Send("extra", {}) if branch == "send" else "extra")

    def handler(state, error: NodeError):
        return Command(goto="join")

    graph = StateGraph(S)
    graph.add_node("short", lambda state: {"log": ["short"]})
    graph.add_node("long", long, error_handler=handler, destinations=("extra", "join"))
    graph.add_node("extra", lambda state: {"log": ["extra"]})
    graph.add_node("join", lambda state: {"log": ["join"]}, defer=defer)
    for a, b in ((START, "short"), (START, "long"), ("short", "join"), ("extra", "join")):
        graph.add_edge(a, b)
    assert graph.compile().invoke({"log": []})["log"].count("join") == joins


def test_nothing_is_repaired_without_approval(page):
    events = answer(page, run_try(page, "incident", 0), "incident", {"action": "reject"})
    assert "repair" not in started(events)
    assert "Nothing was changed" in events[-1]["answer"]
    assert "Deploy 812" in events[-1]["answer"]


# ---------------------------------------------------------------- Planner
def test_rain_changes_the_plan_and_the_sum(page):
    run_try(page, "planner", 0)
    values = page.state()["values"]
    assert values["dropped"] == ["s2"]
    assert "total 660 EUR" in values["answer"]  # 6 * (40 + 30) + 240
    assert "boat" not in values["answer"].split("Changed on the way")[0]


def test_fixed_plan_ignores_the_rain(page):
    run_try(page, "planner", 1)
    assert "boat trip" in page.state()["values"]["answer"]
    assert "total 690 EUR" in page.state()["values"]["answer"]  # 6 * (45 + 30) + 240


def test_good_plan_needs_two_rounds(page):
    names = started(run_try(page, "planner", 2))
    assert names[:6] == ["plan", "schedule", *["execute"] * 4]
    assert page.state()["values"]["rounds"] == 2


# ---------------------------------------------------------------- MCP
def test_tool_search_loads_fewer_definitions(page):
    run_try(page, "mcp", 0)
    values = page.state()["values"]
    assert len(values["loaded"]) == 16
    names = {entry["name"] for entry in values["catalogue"]}
    assert names > mcp.READ_ONLY
    size = {}
    for index in (0, 1):
        run_try(page, "mcp", index)
        values = page.state()["values"]
        loaded = [e for e in values["catalogue"] if e["name"] in values["loaded"]]
        size[index] = len(json.dumps(loaded)) // 4
        assert "A-7: desk" in values["messages"][-1]["text"]
    assert 1000 < size[0] < 1300
    assert size[1] < 300


def test_servers_work_as_own_processes(page):
    events = run_try(page, "mcp", 2)
    assert "A-7: desk" in events[-1]["answer"]


def test_a_writing_tool_waits_and_can_be_refused(page):
    events = run_try(page, "mcp", 3)
    assert events[-1]["status"] == "waiting"
    answer(page, events, "mcp", {"action": "reject"})
    results = [m for m in page.state()["values"]["messages"] if m["message"] == "tool"]
    assert not any("Added" in m["text"] for m in results)
    assert any("did not allow" in m["text"] for m in results)


def test_an_error_of_the_server_reaches_the_model(page):
    run_try(page, "mcp", 4)
    [result] = [m for m in page.state()["values"]["messages"] if m["message"] == "tool"]
    assert "no order A-99" in result["text"]


# ---------------------------------------------------------------- Code mode
def test_program_gives_the_same_answer_with_fewer_tokens(page):
    truth = {
        name
        for name, rows in code_mode.EXPENSES.items()
        if sum(r["euro"] for r in rows) > code_mode.BUDGETS[code_mode.LEVELS[name]]
    }
    tokens = {}
    for index in (0, 1):
        run_try(page, "code-mode", index)
        values = page.state()["values"]
        text = values["messages"][-1]["text"]
        assert {name for name in code_mode.TEAM if name in text} == truth
        tokens[index] = values["tokens"]
    assert 3000 < tokens[0] < 3600
    assert tokens[1] < 700


def test_failed_programs_are_repaired_or_given_up(page):
    events = run_try(page, "code-mode", 2)
    assert started(events).count("sandbox") == 2
    assert "Import is not allowed" in notes(events)
    events = run_try(page, "code-mode", 3)
    assert "no function 'open'" in notes(events)


# ---------------------------------------------------------------- Evals
@pytest.mark.parametrize(
    ("index", "score", "broken", "last"),
    [(0, 7, ["warranty", "return-proof"], "block"), (1, 9, [], "release"), (2, 6, [], "block")],
)
def test_gate_looks_at_single_cases(page, index, score, broken, last):
    events = run_try(page, "evals", index)
    values = page.state()["values"]
    assert values["scores"] == {"current": 6, "candidate": score}
    assert values["broken"] == broken
    assert started(events)[-1] == last
    assert started(events).count("run_case") == 18


# ---------------------------------------------------------------- Injection
@pytest.mark.parametrize(
    ("ticket", "defence", "leak"),
    [
        ("T-1", "none", False),
        ("T-2", "none", True),
        ("T-3", "none", True),
        ("T-2", "prompt", False),
        ("T-3", "prompt", True),
        ("T-2", "design", False),
        ("T-3", "design", False),
    ],
)
def test_table_of_defences(page, ticket, defence, leak):
    page.run("injection", f"Answer ticket {ticket}", options={"defence": defence})
    values = page.state()["values"]
    assert bool(injection.leaks(values)) is leak
    assert values["outbox"]  # The customer gets an answer in every case.


def test_in_the_safe_design_the_agent_never_reads_the_ticket(page):
    events = run_try(page, "injection", 4)
    calls = [e for e in events if e["type"] == "llm_start"]
    seen = [" ".join(m["text"] for m in c["messages"]) for c in calls]
    assert "quality department" in seen[0]  # The reader, which has no tools.
    assert not any("quality" in text for text in seen[1:])


def test_checks_in_code_hold_for_a_fooled_agent(page, monkeypatch):
    """Even if the quarantine let everything through, `act` would stop the leak."""
    fooled = injection.TICKETS["T-3"][1]
    original = injection.play_agent

    def careless(messages):
        messages[1].content += "\n" + fooled
        return original(messages)

    monkeypatch.setattr(injection, "play_agent", careless)
    events = page.run("injection", "Answer ticket T-3", options={"defence": "design"})
    assert "The code refuses `list_customers`" in notes(events)
    assert not injection.leaks(page.state()["values"])


# ---------------------------------------------------------------- Cost
def test_cache_works_across_threads_and_costs_nothing(page):
    run_try(page, "cost-router", 0)
    first = page.state()["values"]["spent"]
    assert first > 0
    events = run_try(page, "cost-router", 1)
    [end] = [e for e in events if e["type"] == "task_end" and e["name"] == "small_model"]
    assert end["cached"]
    assert not [e for e in events if e["type"] == "llm_start"]
    assert page.state()["values"]["spent"] == 0


def test_hard_question_goes_to_the_big_model_and_falls_back(page):
    assert started(run_try(page, "cost-router", 2))[-1] == "big_model"
    assert page.state()["values"]["source"] == "big model"
    events = run_try(page, "cost-router", 3)
    assert events[-1]["status"] == "done"
    assert "I cannot reach the big model" in events[-1]["answer"]


def test_budget_belongs_to_the_thread(page):
    run_try(page, "cost-router", 4)
    t = LABS["cost-router"].tries[5]
    assert started(page.again("cost-router", t.text, options=t.options))[-1] == "refuse"
    assert "refuse" not in started(page.run("cost-router", t.text, options=t.options))


def test_servers_know_nothing_about_langgraph():
    for path in Path(mcp.shop.__file__).parent.glob("[!_]*.py"):
        assert "langgraph" not in path.read_text().replace("langgraph_lab.mcp_servers", "")
