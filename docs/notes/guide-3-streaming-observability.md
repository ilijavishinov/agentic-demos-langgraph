# Streaming and observability

Streaming is for the person who waits. Observability is for the person who repairs. Both come from the same events. This app is an example: the whole panel on the right is built from one stream.

## Stream modes

| Mode | You get | Good for |
| - | - | - |
| `values` | the whole state after each step | simple interfaces |
| `updates` | what each node returned | progress |
| `messages` | tokens of the model, with the node name | chat |
| `custom` | what your node sends with `get_stream_writer()` | "searching source 3 of 5" |
| `tasks` | start and end of each task, with errors | tracing |
| `checkpoints` | each saved checkpoint | debugging |
| `debug` | the last two together with more details | debugging |

```python
async for part in graph.astream(input, config, stream_mode=["updates", "messages"],
                                subgraphs=True, version="v2"):
    print(part["type"], part["ns"], part["data"])
```

`ns` says which subgraph the event comes from. With `version="v2"` every part has the same form.

## What to record

- **Trace**: a tree of all steps, model calls and tools with input, output, time and tokens. This is the Trace tab.
- **Metrics**: requests, errors, time to the first token, time to the end, tokens and cost for each run.
- **Feedback**: what people accepted, edited, rejected or asked again.

LangSmith records traces when you set `LANGSMITH_TRACING=true` and a key. OpenTelemetry is the open standard for the same purpose. Prompts contain personal data, so decide what is masked and how long it is kept.

## How to read a trace

1. Which step is the first one with a wrong output?
2. What exactly was in its input? Often the information was missing there.
3. Is it the prompt, the data, the tool or the model?
4. Where is the time? Look at the longest bar, and for bars that could overlap.

## How this app does it

It asks for all stream modes at once, listens to LangChain callbacks for the exact prompts, and puts a thin layer around the store. All events go into one queue, one JSON line each. The file is `src/langgraph_lab/runner.py`.

## Interview questions

### Which stream mode do you use for a chat interface?
`messages` for the tokens and `updates` or `custom` for the progress. I filter by node, so that people do not see the tokens of internal steps, for example of a planner.

### The agent is slow. What do you do?
I measure first. The trace shows whether the time goes into the model, a tool, or into steps that wait for each other. Then: run independent steps in parallel, shorten prompts, use prompt caching, a smaller model for simple steps, fewer rounds. Streaming does not make it faster, but the wait feels shorter.

### What do you monitor in production?
Error rate, latency, cost for each run, number of steps, how often limits are reached, how often people reject or edit, and the results of an automatic check on a sample. An alarm on the number of steps finds loops early.
