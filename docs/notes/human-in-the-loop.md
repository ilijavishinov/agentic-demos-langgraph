# Human in the loop

`interrupt()` pauses a graph inside a node and waits for a person. It can wait seconds or weeks. Nothing has to keep running, because the state is saved.

```python
decision = interrupt({"question": "Refund 40 EUR?"})     # the run ends here
...
await graph.ainvoke(Command(resume=answer), config)       # same thread_id
```

## The trap that every interviewer likes

**On resume the node starts again from its first line.** Then `interrupt()` returns the answer at once instead of pausing. Everything above it has run twice.

The first experiment shows this bug: a mail is sent before the interrupt, so it goes out twice. The second one puts the mail after it.

## Several people, several questions

With `Send` each refund gets its own `review` task, and each task pauses with its own id. You can answer them one by one:

```python
Command(resume={interrupt_id_1: {...}, interrupt_id_2: {...}})
```

## Rules

- You need a checkpointer and the same `thread_id`.
- Put side effects after the interrupt, or in the next node, or make them idempotent.
- No bare `try/except` around `interrupt()`. It works with an exception.
- Keep the number and the order of interrupts in a node the same. Answers are matched by their position.
- The payload must be JSON.
- Check the answer. It comes from outside. Here `response_schema` does this.
- After a long wait, read prices or stock again. The world has moved on.

## Common shapes

Approve or reject. Edit the arguments of a tool. Ask for missing information. Check the input and ask again. The lab "Middleware and guardrails" shows the ready-made version for tools.

## Interview questions

### How does `interrupt()` work inside?
It raises a special exception. The runtime catches it, saves the payload with the checkpoint and ends the run. `Command(resume=...)` loads the checkpoint and starts the node again. This time `interrupt()` finds the saved answer and returns it.

### What goes wrong if you send an email before `interrupt()`?
It is sent again on resume, because the node starts from its first line. I move it behind the interrupt or into its own node. If it must come first, I use an idempotency key.

### How would you build an approval that takes three days?
The run ends at the interrupt, so nothing is blocked. I save the thread id and the interrupt id with the task, and send the person a link. The answer calls a resume endpoint. I check that this person may approve, that nobody answered before, and that the facts are still valid. After a deadline a job resumes with "expired".

### `interrupt()` or `interrupt_before`?
`interrupt_before` and `interrupt_after` are fixed breakpoints between nodes, good for debugging. `interrupt()` is code: it can depend on a condition, carry data and return an answer. For product features I use `interrupt()`.
