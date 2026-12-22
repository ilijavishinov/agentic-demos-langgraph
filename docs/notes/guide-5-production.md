# Production

A demo works once. A product works for people you do not know, while you change it.

## Changing a graph that is running

LangGraph always runs the **newest** code, also for threads that started with the old one. A thread that waits since last week meets the graph of today.

- Safe: add nodes, change edges, add a key as `NotRequired`.
- Breaks: rename or remove a node where a thread is waiting. Rename a key that old checkpoints contain. Add a required key.
- How to rename: add the new one, use both for a time, then remove the old one when no open thread needs it.
- If old threads must keep the old rules, save a `flow_version` in the state at the start and branch on it.

## Testing

| Level | What | Model |
| - | - | - |
| Node | `graph.nodes["name"].invoke(state)` | none or fake |
| Route | the function of a conditional edge | none |
| Graph | whole run with `InMemorySaver`, interrupts, retries | fake |
| Quality | a set of real questions | real |

The first three are normal tests: fast, always the same, on each commit. This repository does it with its simulated model. The last one is an **evaluation**: it gives a score, not pass or fail, and you compare it before and after a change.

You can grade the result or the way. "Did the test account get the refund?" is better than "Did the agent use exactly these three tools?", because there is often more than one good way. If a model is the judge, compare it with people first.

## Deployment

- The process holds no state. Everything is in the checkpointer and the store, so any server can continue any thread.
- Long runs belong in a queue with workers, not in a web request that may time out.
- Decide what happens when a second message arrives during a run: refuse, wait, stop the first, or start again. This app refuses.
- The LangSmith platform offers an Agent Server with threads, queue and scheduled runs. You can also use your own web server, as this app does.

## Security

- Check that the thread belongs to the user, every time.
- User id and rights come from the login, never from the model.
- Text from tools and web pages is data. It may contain instructions.
- Small rights for each tool. Approval for what cannot be undone.
- Encrypt checkpoints if they contain personal data (`EncryptedSerializer`), delete them after a fixed time, and mask traces.

## Interview questions

### You rename a node and deploy. What can break?
Threads that are paused at this node. Their checkpoint contains the old name, and the new graph does not know it. I keep the old node beside the new one until no thread is waiting there.

### How do you test something that is not deterministic?
I separate. Routes, reducers, tools and limits are code, and I test them with a fake model. For the model I use an evaluation set, run each case several times, and compare averages. Each failure in production becomes a new case.

### How do you scale a LangGraph application?
The servers keep no state, so I can add more. A shared Postgres holds checkpoints. Long runs go through a queue. The first limit is usually the rate limit of the model provider, so I limit parallel work and use backoff.

### A user sends a second message while the agent is still working. What do you do?
There are four choices: refuse, queue, interrupt the first run and keep its progress, or roll it back. For a chat I would interrupt or queue. Two runs that write to the same thread at the same time must never happen.

### What is the first thing you add before going live?
Limits for steps and cost, tracing, and a test set of real questions. Then approval for risky tools. With these I can see problems, and no single run can do much damage.
