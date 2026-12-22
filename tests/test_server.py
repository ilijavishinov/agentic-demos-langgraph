import json
import re

import pytest

from langgraph_lab import library
from langgraph_lab.labs import LABS
from langgraph_lab.server import NOTES, WEB

THREAD = "0" * 32


@pytest.mark.parametrize(
    "body",
    [
        {"lab": "nope", "text": "x"},
        {"lab": "memory", "text": " "},
        {"lab": "memory", "text": "x" * 4001},
        {"lab": "memory", "text": "x", "thread": "../../etc"},
        {"lab": "memory", "text": "x", "user": "root"},
        {"lab": "memory", "text": "x", "provider": "nope"},
        {"lab": "memory", "kind": "explode"},
        {"lab": "time-travel", "kind": "fork", "thread": THREAD},
    ],
)
def test_bad_requests_get_an_explanation(page, body):
    response = page.client.post("/api/run", json=body)
    assert response.status_code == 400
    assert response.json()["error"]


def test_other_sites_cannot_use_the_server(page):
    form = page.client.post("/api/run", data={"lab": "memory"})
    assert form.status_code == 415
    assert page.client.get("/api/content", headers={"host": "evil.example"}).status_code == 400
    assert page.client.get("/../server.py").status_code == 404


def test_answer_without_a_question_is_an_error_event(page):
    page.run("time-travel", "developers")
    events = page.again("time-travel", kind="resume", answers={"x": {"action": "approve"}})
    assert events[-1]["error"]["type"] == "BadRequest"


def test_threads_are_listed_with_their_first_message_and_can_be_deleted(page):
    page.run("handoffs", "I was charged twice")
    page.again("handoffs", "Yes please")
    [thread] = page.client.get("/api/labs/handoffs/threads").json()
    assert (thread["text"], thread["runs"]) == ("I was charged twice", 2)
    page.client.delete(f"/api/threads/{page.thread}")
    assert page.client.get(f"/api/threads/{page.thread}").status_code == 404
    assert page.client.get("/api/labs/handoffs/threads").json() == []


def test_thread_with_contradicting_writes_can_still_be_opened(page):
    page.run("state-reducers", "x", options={"reducer": "none"})
    assert page.state()["checkpoints"]


def test_memories_can_be_deleted(page):
    page.run("memory", "I live in Oslo")
    [memory] = page.client.get("/api/memories").json()
    page.client.post(
        "/api/memories/delete", json={"namespace": memory["namespace"], "key": memory["key"]}
    )
    assert page.client.get("/api/memories").json() == []


@pytest.mark.parametrize("lab", LABS)
def test_events_fit_the_drawing(page, lab):
    """Every node that runs must exist in the map, or the page cannot light it up."""
    text = next(t.text for t in LABS[lab].tries if t.text)
    drawn = page.client.get(f"/api/labs/{lab}/graph").json()
    for event in page.run(lab, text):
        if event["type"] == "task_start":
            graph = drawn["subgraphs"][event["graph"]] if event["ns"] else drawn["root"]
            assert event["name"] in graph["nodes"]


def test_concepts_notes_and_links_are_complete():
    concepts = library.concepts()
    used = {c for lab in LABS.values() for c in lab.concepts}
    assert used <= set(concepts)
    assert {c["lab"] for c in concepts.values()} <= set(LABS)
    stems = {path.stem for path in NOTES.glob("*.md")}
    assert set(LABS) <= stems
    for path in NOTES.glob("*.md"):
        text = path.read_text()
        assert text.startswith("# ")
        head, questions = text.split("\n## Interview questions\n")
        assert questions.count("\n### ") >= 3
        for target in re.findall(r"\(#lab/([\w-]+)\)", head):
            assert target in LABS


def test_taught_concepts_exist(page):
    for lab in LABS.values():
        text = next(t.text for t in lab.tries if t.text)
        for event in page.run(lab.id, text):
            for note in event.get("notes", []):
                assert not note["concept"] or note["concept"] in library.concepts(), note


def test_page_loads_nothing_from_other_servers():
    for path in WEB.iterdir():
        links = re.findall(r"https?://[^\s\"'`)>]+", path.read_text())
        assert set(links) <= {"http://www.w3.org/2000/svg"}, path.name


def test_content_is_plain_json(page):
    content = page.client.get("/api/content").json()
    assert len(content["labs"]) == len(LABS)
    assert json.dumps(content)
