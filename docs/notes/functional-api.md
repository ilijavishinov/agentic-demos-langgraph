# Functional API

The same runtime without drawing a graph. You write normal Python and mark two things: `@entrypoint` is the workflow, `@task` is a piece of work whose result is saved.

```python
@entrypoint(checkpointer=checkpointer)
async def newsletter(topic, *, previous=None):
    facts = await asyncio.gather(look_up("history"), look_up("today"))   # parallel
    text = await compose(topic, facts)
    decision = interrupt({"question": "Publish this?"})
    ...
```

## What happens on resume

The function starts again **from the top**. But each finished task returns its saved result at once. In the lab each fact contains the time of the lookup. After you approve, the times are still the old ones: the lookup did not run again.

## `previous` and `entrypoint.final`

There is no shared state. The return value of the last run on this thread comes back as `previous`. With `entrypoint.final(value=..., save=...)` the caller gets one thing and the next run gets another.

## Which API?

| | Graph API | Functional API |
| - | - | - |
| Control flow | nodes and edges | `if`, `for`, function calls |
| State | shared, with reducers | local variables |
| Checkpoint | after each super-step | task results are added to one checkpoint |
| Drawing, time travel | yes, in detail | hardly |
| Good for | many paths, teams, agents | existing code, linear flows |

They use the same runtime and can call each other.

## Common mistakes

- Random values, the current time or an API call outside of a task. On resume they give another result, and saved results may be matched to the wrong call. This must be deterministic.
- Side effects outside of a task. They run again on each resume.
- Results that are not JSON. They cannot be saved.

## Interview questions

### Why must an entrypoint be deterministic?
On resume it runs from the beginning, and saved task results are matched by their order. If a random value leads to another branch, the order changes and the results no longer fit. So everything random or external goes into a task.

### Graph API or Functional API?
Graph API when the structure matters: branches, loops, parallel agents, a shared state, a picture for the team. Functional API when I have a Python function that works and want to add saving, resume and approval with few changes.

### What is the difference between a task and a node?
A node reads and writes the shared state and is started by edges. A task is a function that my code calls, with normal arguments and a future as a result. Both are saved, retried and streamed by the same runtime.
