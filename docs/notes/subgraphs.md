# Subgraphs

A graph can be a part of another graph. You use this to reuse a part, to give a team its own area, or to keep state and context apart.

## Two ways to connect

**As a node**, when both share keys. The shared keys are passed automatically, the others stay inside.

```python
desk.add_node("tidy", tidy_graph)
```

**Called in a node**, when the keys differ. Your function translates in both directions.

```python
async def ask_expert(state):
    result = await expert_graph.ainvoke({"topic": state["question"]})
    return {"answer": result["reply"]}
```

## Three ways to remember

| `compile(checkpointer=...)` | Name | Behaviour |
| - | - | - |
| `None` (default) | per invocation | starts empty at each call, but can pause and continue |
| `True` | per thread | remembers earlier calls on this thread |
| `False` | stateless | no checkpoints, so no `interrupt()` inside |

Only the parent gets the real checkpointer object. Experiments 1 to 4 show the difference: "I remember 1 question" and "I remember 2 questions".

## The duplicate trap

If the subgraph shares a key that has `operator.add`, it receives the whole list, adds to it, and returns the whole list. The parent then adds this list to its own. Entries appear twice. Experiment 5 shows it. Give the subgraph an own key, or do not share the list. `add_messages` does not have this problem, because it matches by id.

## Namespaces

Each subgraph run has a name such as `tidy:4f1c…`. Streams (`subgraphs=True`) and checkpoints use it. Deeper levels are joined with `|`.

## Common mistakes

- `checkpointer=True` and two parallel calls of the same subgraph. Both write to the same namespace. Allow one call at a time.
- A subgraph for everything. A normal function is often enough.

## Interview questions

### When do you use a subgraph?
When a part has its own state or its own message history, when several graphs use it, or when another team owns it. The agreement between them is the input and output schema. I would not use one just to make the drawing nicer.

### How do parent and subgraph exchange data?
Through shared keys if the compiled graph is the node. Otherwise a function calls it and maps the values. From the inside a node can also return `Command(graph=Command.PARENT, goto=...)` to jump in the parent.

### Should a subagent remember earlier calls?
Usually no. A fresh start is predictable and allows parallel calls, and the caller writes a complete task. I use `checkpointer=True` only when the user really continues a conversation with this subagent.

### What happens with an interrupt inside a subgraph?
It goes up to the parent, and the whole run pauses. On resume the subgraph goes on from its own checkpoint. If a node called it as a function, this node starts again from its first line. So code before the call runs twice.
