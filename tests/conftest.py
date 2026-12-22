import json

import pytest
from starlette.testclient import TestClient

from langgraph_lab.server import create_app


class Page:
    """Talks to the server like the page does."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def run(self, lab: str, text: str = "", kind: str = "input", **body) -> list[dict]:
        body = {"lab": lab, "text": text, "kind": kind, "pace": 0, **body}
        response = self.client.post("/api/run", json=body)
        assert response.status_code == 200, response.text
        events = [json.loads(line) for line in response.text.splitlines()]
        self.thread = response.headers["x-thread"]
        return events

    def again(self, lab: str, text: str = "", kind: str = "input", **body) -> list[dict]:
        return self.run(lab, text, kind, thread=self.thread, **body)

    def state(self) -> dict:
        return self.client.get(f"/api/threads/{self.thread}?runs=1").json()


@pytest.fixture
def page(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        yield Page(client)


def started(events: list[dict]) -> list[str]:
    return [e["name"] for e in events if e["type"] == "task_start" and not e["ns"]]


def notes(events: list[dict]) -> str:
    return "\n".join(n["text"] for e in events for n in e.get("notes", []))
