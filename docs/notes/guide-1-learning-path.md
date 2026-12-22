# Learning path

This page says in which order to use the labs, and what you should be able to explain after each one.

## How to use a lab

1. Click an experiment and watch the graph on the right.
2. Read **Steps**. It explains the run line by line. Click a label to learn the idea.
3. Open the tab that fits the lab: Trace for speed and prompts, State for reducers, Memory, Checkpoints.
4. Click a node in the graph. **Code** jumps to its function.
5. Say the answers in **Notes** aloud before you open them.

## The order

| Day | Labs | You can explain |
| - | - | - |
| 1 | [State and reducers](#lab/state-reducers), [Agent loop](#lab/agent-loop), [Router and critic](#lab/workflows) | state, node, edge, reducer, super-step, tool calling, workflow or agent |
| 2 | [Memory](#lab/memory), [Human in the loop](#lab/human-in-the-loop), [Time travel](#lab/time-travel) | checkpointer or store, interrupt and resume, replay and fork |
| 3 | [Fault tolerance](#lab/fault-tolerance), [Subgraphs](#lab/subgraphs), [Functional API](#lab/functional-api) | retries, idempotency, durable execution, namespaces |
| 4 | [Middleware](#lab/middleware), [Supervisor](#lab/supervisor), [Handoffs](#lab/handoffs) | guardrails, context isolation, multi-agent patterns |
| 5 | [Deep research](#lab/research), [NL2SQL](#lab/nl2sql), [Agentic RAG](#lab/agentic-rag) | how the parts make a product, and why you chose them |
| 6 | [Email assistant](#lab/email-assistant), [Incident investigator](#lab/incident), [Planner](#lab/planner) | ambient agents, hypotheses, plan-and-execute, `defer` |
| 7 | [MCP tools](#lab/mcp), [Code mode](#lab/code-mode) | MCP, tool search, sandboxes |
| 8 | [Evaluation harness](#lab/evals), [Prompt injection](#lab/injection), [Cost control](#lab/cost-router) | evals, judges, trust boundaries, caches, routing, budgets |

If you have little time, take days 1, 2 and 8.

## LangGraph in one minute

LangGraph is a runtime for long-running agents with state. You describe the work as a graph: a shared state, nodes that return updates, and edges that choose what runs next. The runtime executes it in super-steps and saves a checkpoint after each. From these checkpoints come conversation memory, pauses for people, recovery after a crash, and time travel. It does not write prompts for you and does not choose a model. LangChain's `create_agent` is a ready-made agent that is built on it.

## Interview questions

### Why LangGraph and not a simple `while` loop?
For a small agent the loop is fine, and I would start there. LangGraph helps when I need to save progress, wait for people, continue after a crash, run branches in parallel, or stream what happens. I would have to build all of that myself.

### What is the difference between LangChain, LangGraph and LangSmith?
LangChain has the building blocks: models, tools, and `create_agent`. LangGraph is the runtime below, for control over state and flow. LangSmith is a platform to trace, evaluate and deploy. Each works without the others.

### Which weaknesses does LangGraph have?
It is one more abstraction to learn. Reducers, the restart of nodes and checkpoint compatibility surprise people. State that grows makes checkpoints large. For a fixed pipeline without pauses it can be too much. And it does not make a weak prompt better.
