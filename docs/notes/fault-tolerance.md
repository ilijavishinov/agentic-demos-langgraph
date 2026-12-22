# Fault tolerance

Agents run long and call many services, so something always fails. LangGraph has one answer for each kind of failure.

| Trouble | Answer | In the lab |
| - | - | - |
| Short network error | `RetryPolicy` with growing pauses | Shaky network |
| A call that never returns | `TimeoutPolicy` | A hanging service |
| The service is really down | `error_handler`, undo earlier steps | Service is down |
| The process or a later node crashes | continue from the checkpoint | Crash, then continue |
| The model used a tool wrongly | give the error to the model | Agent loop |
| Information is missing | ask with `interrupt()` | Human in the loop |

```python
graph.add_node(
    charge_card,
    retry_policy=RetryPolicy(max_attempts=3, retry_on=(ConnectionError, NodeTimeoutError)),
    timeout=TimeoutPolicy(run_timeout=1.5),
    error_handler=compensate,
)
```

## Pending writes

In the crash experiment `send_receipt` and `print_label` run in the same super-step. The label fails. The receipt is finished, and its result is saved beside the checkpoint. When you press Continue, only the label runs again. In Trace the receipt is marked as "reused", and it was mailed once.

## At least once

A crash can happen after the card was charged but before the result was saved. Then the node runs again. LangGraph cannot prevent this, and no other workflow engine can. The solution is an **idempotency key** that is the same on each attempt, such as `charge:A-100`. The payment service then knows that it has seen this request.

Do not make a random key inside the node. The next attempt would make another one.

## Durability modes

- `exit`: saves only at the end. Fastest, but a crash loses the run.
- `async`: saves while the next step runs. A small risk remains. This is the default.
- `sync`: saves before the next step starts. Safest, a little slower.

## Common mistakes

- Repeating everything. An error such as "wrong password" does not go away. Retry only what can heal.
- Retries at several levels. Three in the client and three in the node are nine calls.
- A timeout does not undo the work of the other service. It may have succeeded. Again: idempotency.

## Interview questions

### What happens if your server crashes in the middle of a run?
The last checkpoint is still in the database. I call the graph with `None` as input and the same `thread_id`, and it goes on with the open super-step. Tasks of that step which had finished are not repeated. The one that was running starts from its first line, so its side effects must be idempotent.

### What is durable execution?
Progress is saved while the program runs, so it can stop at any time and go on later, on another machine too. For this the saved steps must be small enough, side effects must be idempotent, and random values or times must be saved instead of made again.

### How do you undo a step in an agent?
With compensation, also called the saga pattern. For each action I define the opposite one: reserve and release, charge and refund. An error handler runs the opposite actions for the steps that were done. A checkpoint can bring back the state, but not an email.

### Does LangGraph guarantee that a node runs exactly once?
No, at least once. Exactly once is not possible for effects outside its own database. At least once plus idempotency gives the same result for the user.
