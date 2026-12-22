# Short-term and long-term memory

This is asked in almost every LangGraph interview. Two different systems have similar names.

| | Short-term | Long-term |
| - | - | - |
| Remembers | one conversation | the person, across conversations |
| Stored by | checkpointer | store |
| Found by | `thread_id` | namespace and key, or search |
| Written | automatically after each super-step | when your code calls `put` |
| Holds | the whole state | JSON documents |
| Problem | grows too long | becomes old, wrong or private |

```python
graph = builder.compile(checkpointer=checkpointer, store=store)
await graph.ainvoke(input, {"configurable": {"thread_id": "42"}}, context=Context(user_id="ana"))
```

## Follow the experiment

1. Say your name. `remember` takes the fact out and writes it to the store under `(user, "facts")`.
2. Ask in the same thread. Both memories know the answer.
3. Ask in a new thread. The state is empty, but the store still knows. Now switch to the user marko: nothing is found, because that namespace is empty.
4. With a limit of two messages, old messages become a summary and leave the state.

Keep the Memory tab open. You see both sides at once.

## Three kinds of long-term memory

- **Semantic**: facts. "Ana is vegetarian."
- **Episodic**: what happened. Past solutions that serve as examples.
- **Procedural**: how to behave. Instructions that the agent improves over time.

## When to write memories

In the run, as here: the next message can use it at once, but the person waits longer. Or in the background after the conversation: no waiting, and one pass sees the whole conversation, but the memory arrives late.

## Common mistakes

- `user_id` taken from the model or from the message. It must come from your login. Here it comes through the runtime context.
- Never deleting. Use stable keys, so that a new city replaces the old one, and give people a way to see and delete what is stored.
- Trusting the search. It always returns the nearest items, even when none fits. Look at the score.
- Cutting messages between a tool call and its result. The history is then invalid.

## Interview questions

### What is the difference between a checkpointer and a store?
The checkpointer saves the state of one thread after each super-step. It gives conversation memory, pause and resume, time travel and recovery. The store is a key-value database with namespaces that all threads share. The checkpointer works by itself. To the store I write on purpose.

### A user says "as I told you last week". What must your system have?
A store with memories in a namespace of this user. A step that takes facts out of conversations, and a step that searches them before the model is called. The thread alone does not help, because last week was another thread.

### The conversation gets too long. What can you do?
Trim: keep only the last messages. Summarise: replace old messages with a summary. Clear: remove large old tool results. Or keep the history and select what goes into the prompt. In LangGraph I delete with `RemoveMessage`, or I trim only the input of the model and leave the state complete.

### How do you stop one user from seeing the memories of another?
The namespace starts with the user id, and the id comes from authentication through the runtime context. The model never chooses the namespace. The same holds for threads: before I load a `thread_id`, I check that it belongs to this user.

### Which checkpointer do you use in production?
Postgres, or the one of the managed platform. `InMemorySaver` is for tests, because everything is lost at a restart. SQLite is fine for one machine, like this app. I also plan how long checkpoints are kept, because each super-step writes one.
