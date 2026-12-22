# Supervisor and subagents

One agent talks to you. It uses other agents as tools. The experts never see the conversation and never talk to you.

```python
@tool
async def ask_flight_expert(task: str) -> str:
    """Ask the flight expert. Write a complete task."""
    result = await flight_agent.ainvoke({"messages": [HumanMessage(task)]})
    return result["messages"][-1].text
```

## Why this helps

- **Context isolation**: the inner searches stay with the expert. The supervisor gets one sentence. Its context stays small.
- **Parallel work**: two tool calls in one answer run at the same time. In Trace the two experts overlap.
- **Clear ownership**: each expert can be built, tested and changed alone.

## What it costs

More model calls: the supervisor thinks before and after each expert. And information can be lost on both ways. If the task says "find a hotel" and leaves out the budget, the expert cannot know it.

## Common mistakes

- Vague tasks. The tool description must tell the supervisor to write everything down.
- An expert whose important result is in the middle of its work. Only the last message comes back, so ask it to put everything there.
- Several agents where one agent with five tools would do.

## Interview questions

### When do you need more than one agent?
When one context becomes too full, when parts can work in parallel, when different people own the parts, or when parts need different rights. The number of tools alone is a weak reason. I start with one agent and split when tests show a problem.

### What does a subagent get, and what does it return?
It gets a complete task, not the conversation, and only its own tools. It returns a short result in an agreed form. For large results it can save a file or a state key and return the place. How much passes over this border is the most important design decision.

### Supervisor or handoffs?
With a supervisor all answers go through one agent. This is good for parallel work and for combining results. With handoffs the expert talks to the user directly. This is good for a conversation in stages, such as customer support, and saves calls in later turns.

### How do you find errors in a multi-agent system?
With one trace that contains all levels. I look for the first wrong handover: was the task complete, was the answer used. I also test each expert alone with fixed tasks, so that I know whether the expert or the coordination is at fault.
