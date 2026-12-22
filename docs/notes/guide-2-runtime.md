# How the runtime works

You can use LangGraph without this page. But it makes the strange errors easy to understand.

## Pregel

`compile()` turns your graph into a `Pregel` object. It works in rounds, the super-steps:

1. **Plan**: which nodes have received something new?
2. **Execute**: run all of them in parallel. They do not see each other's updates.
3. **Update**: apply all writes to the channels with their reducers. Save a checkpoint.

It repeats this until no node is due, or the recursion limit is reached.

## Channels

Each key of the state is a channel.

| Channel | Behaviour | You get it from |
| - | - | - |
| `LastValue` | keeps the last value, only one write per step | a key without a reducer |
| `BinaryOperatorAggregate` | merges with a function | `Annotated[list, operator.add]` |
| `Topic` | collects many values | used inside for `Send` |
| `EphemeralValue` | lives for one step only | used inside for edges |
| `DeltaChannel` (beta) | saves only the change | long message lists |

Edges are channels too. An edge writes to `branch:to:decide`, and the node `decide` listens to it. In Trace you do not see this, but in Stream each task lists its `triggers`.

## What follows from this

- `InvalidUpdateError`: two writes to one `LastValue` in the same step.
- Parallel nodes cannot talk to each other. Their updates arrive in the next step.
- If one node of a step fails, the updates of this step are not applied. The finished ones wait as pending writes.
- The slowest node decides how long a step takes.

## Checkpoints in the database

One row for each super-step: values, versions of the channels, what comes next, and the parent. A second table holds the writes of single tasks. The steps are numbered: -1 is the input, 0 is the state after the input was read.

## Interview questions

### Explain the execution model of LangGraph.
It is based on Pregel, also called bulk synchronous parallel. In each super-step all nodes that received a message run in parallel, then their writes are merged with reducers, then a checkpoint is saved. This makes parallel runs predictable, because the result does not depend on which node was faster.

### Why can parallel nodes not see each other's updates?
Writes become visible only after the super-step. So there are no race conditions on the state. If one node needs the result of another, it belongs in a later step.

### The checkpoints of a long conversation are huge. Why, and what do you do?
The message list is saved again and again as it grows. I summarise or trim old messages, keep large data outside the state and store only a reference, delete old checkpoints, or use a `DeltaChannel`, which saves only the changes but is still in beta.
