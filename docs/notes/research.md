# Deep research agent

A question comes in. The agent plans, asks you, sends out several researchers at once, looks for gaps, and writes a report with sources. Most ideas of the other labs appear here together, so it is a good project to describe in an interview.

## The parts

| Step | What it does | Pattern |
| - | - | - |
| `recall` | Finds your earlier questions in the store | long-term memory |
| `plan` | Splits the question into tasks | structured output |
| `approve` | Waits for you | `interrupt()` |
| `researcher` | One copy for each task, in parallel. Each is a small agent with a search tool | `Send`, subgraph, tool loop |
| `reflect` | Finds a gap and starts another round, at most two | reflection with a hard limit |
| `write` | Writes the report from the findings only | orchestrator and workers |
| `remember` | Saves that you researched this | store |

## The line that does the most

```python
return Command(
    update={"tasks": tasks},
    goto=[Send("researcher", {"task": t}) for t in tasks],
)
```

`Send` starts a node with its own input. The number of researchers is not known when you build the graph. The plan decides it at run time. All results land in `findings`, which has the reducer `operator.add`.

## Why each researcher is a subgraph

A researcher reads many search results. If they all went into the shared state, the prompt of the writer would become long and expensive. The subgraph keeps its messages to itself and returns only a short note with sources. This is called context isolation.

## Try this

- Set the speed to slow and watch three researchers work at once. In Trace their bars lie above each other.
- Edit the plan before you approve it. Add a line, and one more researcher starts.
- Open Checkpoints and fork from the step whose next node is `write`.

## Common mistakes

- No limit for the rounds. A critic always finds something. The code must end the loop, not the model.
- Trusting web text. Search results can contain instructions for the model. Treat them as data, and give the researcher no tool that can do harm.
- Citing sources that nobody used. Here the condenser says which numbers it used, and code checks that these numbers exist.

## Interview questions

### Design a deep research agent. Which nodes and which state would you use?
Plan, approve, research in parallel, reflect, write. The state holds the question, the tasks, the findings with a reducer, a round counter and the report. Each researcher is a subgraph with its own messages. I would name the limits early: how many researchers, how many rounds, how many searches each. They decide cost and latency.

### Why `Send` and not normal parallel edges?
Normal edges are fixed when the graph is built. With `Send` the number of copies depends on the state, and each copy gets its own input. It is the map part of map-reduce. The reducer on `findings` is the reduce part.

### One of five researchers fails. What happens?
Without care the super-step fails and the run stops. The results of the other four are saved as pending writes, so a continued run repeats only the failed one. For a better experience I add a retry policy, and I let a researcher return "nothing found" instead of raising an error, so that the report can still be written.

### How do you keep the cost under control?
Limits in code for workers, rounds and searches. Short notes instead of full pages in the shared state. A smaller model for the researchers if tests show that it is good enough. And a trace of every run, to see where the tokens go.

### How would you evaluate it?
Three levels. Each part alone: does the plan cover the question, is each cited source real and does it support the sentence. The whole: a set of questions with key facts that the report must contain. Then production: how often people edit the plan or ask again. I would look at the first failures by hand before I let a model judge.
