# Handoffs

The conversation moves from one agent to another, like a call that is transferred. The new agent talks to you directly and keeps the conversation until it passes it on.

```python
return Command(
    goto="billing",
    graph=Command.PARENT,                  # leave the inner graph
    update={"active_agent": "billing", "messages": [asked, answered]},
)
```

## Three things that must be right

1. **`Command.PARENT`**: the tool runs inside the graph of the agent. The other agents are nodes of the parent.
2. **`active_agent` in the state**: your next message starts at billing, not at the reception. In the map the edge from start goes directly there.
3. **A valid history**: the tool call and its `ToolMessage` move together. A call without an answer is refused by most model providers.

## How much history moves?

All of it is simple, but long and full of details from other agents. Only the last messages, or a summary, is smaller, but something may be missing. Here only the call and its answer are added to the shared messages.

## Common mistakes

- Two agents that send the person back and forth. Count the handoffs and stop at a limit.
- All agents have the same tools. Then nobody knows who should do what.
- Leaving out the pair of call and answer.

## Interview questions

### How does a handoff work in LangGraph?
The model calls a transfer tool. The tool returns a `Command` with the target in `goto`, `Command.PARENT` as graph, and an update with `active_agent` and the messages. The parent goes on with the other agent. Because `active_agent` is saved with the thread, the next message goes there too.

### What are the main multi-agent patterns?
Subagents: one agent uses others as tools. Handoffs: the active agent changes. Router: a first step chooses one or more agents, and the results are combined. Skills: one agent loads special instructions when it needs them. And your own graph that mixes these.

### Why does the ToolMessage matter in a handoff?
A tool call must be followed by its result. The handoff leaves the inner graph before the tool node writes one, so I add it by hand. If it is missing, the next model call fails with an error about the message order.
