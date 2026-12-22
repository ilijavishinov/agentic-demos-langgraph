"""langgraph-lab: starts the page on a free random port, or on the one you name."""

from __future__ import annotations

import argparse
import json
import os
import socket
from pathlib import Path

import uvicorn

from langgraph_lab.server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="langgraph-lab", description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="default: a free random port")
    parser.add_argument("--data", type=Path, default=Path("var"), help="where the databases live")
    given = parser.parse_args()
    # Binding here, not in uvicorn, tells us the port before the server starts.
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", given.port))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    app = create_app(given.data)
    (given.data / "server.json").write_text(json.dumps({"url": url, "pid": os.getpid()}))
    print(f"LangGraph Lab runs at {url}", flush=True)
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[listener])


if __name__ == "__main__":
    main()
