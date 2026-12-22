# LangGraph Lab

Learn LangGraph and agent orchestration by watching agents run. You start an experiment, the graph lights up, and a panel on the right shows what happens inside: every step explained, the trace, the state, both kinds of memory, and all checkpoints.

![A research run: the graph and the trace while three researchers work](docs/screenshot.png)

It has 23 labs, 89 concepts and 116 interview questions with answers. Each lab is a real LangGraph graph in one short file.

## Run it

You need Python 3.13 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/ilijavishinov/agentic-demos-langgraph.git
cd agentic-demos-langgraph
uv run langgraph-lab              # picks a free port and prints the address
uv run langgraph-lab --port 8000  # or choose one
```

No key is needed. The default model is **simulated**: it follows simple rules, so runs are free and always the same. The graphs, checkpoints, interrupts and memory around it are real.

Start with the page "Learning path" on the left.

## The labs

| Lab | What you learn |
| - | - |
| **Use cases** | |
| Deep research agent | plan, approval, parallel researchers with `Send`, reflection, report with sources |
| NL2SQL agent | schema linking, repair loop, read-only rights, approval of the query |
| Agentic RAG | grade the results, search again, admit when nothing fits |
| Email assistant that learns | ambient agent: notify, question, review; rules from your corrections |
| Incident investigator | several theories in parallel, evidence against them, `defer`, repair with approval |
| Plan, execute, replan | a plan as data, parallel steps, changing the plan |
| **Foundations** | |
| State and reducers | super-steps, parallel writes, `InvalidUpdateError` |
| Agent loop from scratch | tool calling, `ToolNode`, errors the model can repair, recursion limit |
| Router and critic loop | routing, prompt chaining, evaluator and optimizer |
| **Memory and persistence** | |
| Short-term and long-term memory | checkpointer and store side by side, summaries |
| Human in the loop | `interrupt()`, resume, why a node runs twice |
| Time travel | replay and fork |
| Fault tolerance | retry, timeout, error handler, continue after a crash |
| Subgraphs | two ways to connect, three ways to remember, namespaces |
| Functional API | `@entrypoint` and `@task` |
| **Agents and orchestration** | |
| Middleware and guardrails | hooks, personal data, limits, approval of tools |
| Supervisor and subagents | agents as tools, context isolation |
| Handoffs | `Command.PARENT`, the active agent |
| MCP tools | two MCP servers, tool search, approval of tools that write |
| Code mode | one program for many tool calls, in a small sandbox |
| **Quality, safety and cost** | |
| Evaluation harness | test cases, code grades, a judge model, a release gate |
| Prompt injection | an attack that works, and a design that stops it |
| Cost control | node cache, small and big model, fallback, budget |

All notes are also in [docs/notes](docs/notes), so you can read them on GitHub.

## The panel

| Tab | Shows |
| - | - |
| Steps | what happened and why, with a link to each concept |
| Trace | time, prompts, tool calls and tokens of each step |
| State | every key, its reducer, and what the last step changed |
| Memory | short-term (this thread) beside long-term (all threads) |
| Checkpoints | the history, with Replay and Fork |
| Stream | the raw events of each stream mode |
| Code | the lab's source. Click a node to jump to its function |
| Notes | explanation, common mistakes, interview questions |

The slider under the graph goes back to any moment of the run.

## Use a real model

Choose the model on the left. A choice appears only if it can work on your machine.

- **Claude Code login**: if the `claude` command is installed and signed in. It uses your plan.
- **Claude API**:

  ```bash
  ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
  ```

The model is `claude-opus-5-6` with medium effort. The lab "Cost control" also uses `claude-haiku-5-5`. Change them with `LANGGRAPH_LAB_MODEL`, `LANGGRAPH_LAB_SMALL_MODEL` and `LANGGRAPH_LAB_EFFORT`. Opus 5.6 needs 30-day data retention, so use `claude-opus-5-5` if your organization has zero data retention. If the API declines a request for safety reasons, it may answer with another Claude model (`fallbacks: "default"`).

## Good to know

- The server listens on 127.0.0.1 only and has no login. Do not put it on the internet as it is.
- Threads, traces and memories are saved in `var/`. Delete the folder to start fresh.
- The search in the store uses a toy embedding that compares words. A real project needs a real one.
- In the research lab, "the web" sends your search words to DuckDuckGo and reads only the short excerpts, not the pages.

## Development

```bash
uv run pytest -n 4 -q     # 213 tests with the simulated model
uv run ruff check src tests
```

| File | Purpose |
| - | - |
| `src/langgraph_lab/labs/` | one file for each lab |
| `src/langgraph_lab/runner.py` | runs a graph and turns everything into events |
| `src/langgraph_lab/narrator.py` | explains the events in words |
| `src/langgraph_lab/server.py` | JSON API and streaming |
| `src/langgraph_lab/web/` | the page, plain JavaScript without a build step |

To add a lab, copy one of the files, define `LAB`, and add it to `labs/__init__.py` with a note in `docs/notes/`.
