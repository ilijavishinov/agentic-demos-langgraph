# State and reducers

Everything in LangGraph starts here. A graph is a shared state, nodes that return updates, and edges that say what runs next.

## The model in your head

- **State**: a `TypedDict`. Each key is a channel.
- **Node**: a function. It gets the state and returns only the keys that change.
- **Reducer**: a function `(old, new) -> merged` for one key. Without one, the last value wins.
- **Super-step**: all nodes that are due run together. Their updates are merged when all of them have finished.

```python
class Review(TypedDict):
    change: str                                    # last value wins
    notes: Annotated[list[str], operator.add]      # lists are joined
    risk: Annotated[int, highest]                  # your own function
```

## What the lab shows

Three reviewers start in the same super-step and all write to `notes`. With the reducer you get three notes. Without it LangGraph raises `InvalidUpdateError`, because it cannot know which of the three values you want.

During a super-step no node sees the updates of the others. So the result does not depend on which one is faster.

## Input and output schema

`StateGraph(Review, input_schema=Input, output_schema=Output)` shows the caller only what matters. The full state stays inside.

## Common mistakes

- Changing `state["notes"]` in place. Return an update instead.
- Returning `[]` to clear a list. With `operator.add` this adds nothing. Use `Overwrite([])`.
- Using the built-in `max` as a reducer. LangGraph reads the signature of the function, and `max` has none. A small own function works.
- Forgetting that a second message on the same thread meets the old state. Lists go on growing.

## Interview questions

### What is a reducer and when do you need one?
It decides how an update is merged into a key. I need one when several nodes write the same key in one super-step, or when values should add up over time, such as messages. Without a reducer the last value replaces the old one, and two parallel writes are an error.

### What is a super-step?
One round of the runtime. All nodes that have received a message run in parallel, then their writes are applied together, then a checkpoint is saved. It comes from Google's Pregel model. Nodes in a sequence belong to different super-steps.

### Two parallel branches have different lengths. When does the join node run?
With `add_edge(["a", "b"], "join")` it waits for both. With two separate edges it runs each time one of them arrives, so with branches of different length it can run twice. The list form or `defer=True` avoids that.

### What does `add_messages` do that `operator.add` does not?
It matches messages by id. A new id is added, an existing id is replaced, and a `RemoveMessage` deletes. It also turns dictionaries into message objects. That is why streaming, editing and trimming a conversation work.

### `TypedDict`, dataclass or Pydantic for the state?
`TypedDict` is the usual choice and the fastest. A dataclass gives default values. Pydantic validates the input of nodes at run time, which costs time. I validate at the borders, for example the output of a model, and keep the state simple.
