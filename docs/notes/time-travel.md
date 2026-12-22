# Time travel

Each super-step leaves a checkpoint. You can go back to any of them, run again, or change something first.

| | Replay | Fork |
| - | - | - |
| Call | `invoke(None, old_config)` | `update_state(old_config, values)`, then `invoke(None, new_config)` |
| State | as it was | changed by you |
| Use | was it bad luck? | what if the plan had been different? |

## What really happens

- Nodes **before** the checkpoint do not run again. Their results are in the state.
- Nodes **after** it do run again, with all model calls and side effects. A replay is not a recording.
- The old history stays. The new checkpoints form a second branch. In the Checkpoints tab the other branch is marked.

## Try this

1. Run it once. The topic is random.
2. Replay from the checkpoint whose next node is `pick_topic`. The topic may change. Replay from `outline`: the topic stays.
3. Fork at `outline` with your own topic. Only the later steps run.

## What is in a checkpoint

The values of all channels, the nodes that come next, the config with `thread_id` and `checkpoint_id`, the parent, and metadata such as step and source. `source` is `input`, `loop`, `update` or `fork`.

## Common mistakes

- Expecting `update_state` to replace a list that has a reducer. The update goes through the reducer.
- Forgetting `as_node`. The graph goes on as if this node had written the update. Usually LangGraph can tell, but in unclear cases you must say it.
- Replaying a payment. Side effects happen again, so they need idempotency keys.

## Interview questions

### How do you debug an agent that failed in production?
I open the trace to find the first wrong step. With the thread id I load the state history and take the checkpoint before that step. I replay it to see whether the error is stable. Then I fork with a changed value or run the new code from there. I do not pay for the earlier steps again. Finally the case becomes a test.

### Is a replay deterministic?
No. Finished steps come from the checkpoint, but all later nodes run again. A model or an API can answer differently.

### What does `update_state` do?
It writes a new checkpoint as if a node had returned this update, so reducers apply. The old checkpoint stays as it is. `as_node` says which node it pretends to be, and that decides what runs next.
