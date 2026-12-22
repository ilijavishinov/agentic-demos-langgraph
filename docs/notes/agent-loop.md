# Agent loop from scratch

An agent is a model in a loop with tools. This lab builds the loop by hand with two nodes, so that nothing is hidden. `create_agent` from LangChain builds the same graph for you.

```python
def route(state) -> Literal["tools", "__end__"]:
    return "tools" if state["messages"][-1].tool_calls else END
```

## How one round works

1. The model gets the system prompt, the conversation and a description of each tool.
2. It answers with text, or with tool calls: a name and arguments. It does not run anything itself.
3. `ToolNode` runs all calls of this answer in parallel. Each result becomes a `ToolMessage` with the id of its call.
4. The model gets everything again and decides anew.

## Errors that the model can repair

With `handle_tool_errors` an exception becomes a message such as "Error: No station called 'Скопје'. Known: Skopje, Lisbon, Oslo." The model reads it and corrects its call. So write error messages for the model: say what is wrong and what is allowed.

## The recursion limit

It counts super-steps, not model calls. One tool round costs two: the model and the tools. The limit stops an endless loop with a `GraphRecursionError`. To stop politely, read `RemainingSteps` in the state, as the lab "Router and critic loop" does.

## Common mistakes

- A tool call without a `ToolMessage`. Most model providers then refuse the next request.
- Too many tools with similar descriptions. The model mixes them up.
- Tools that return a whole page. Every later call pays for these tokens again.

## Interview questions

### Explain the agent loop in one minute.
The model gets messages and tool descriptions. If it answers with tool calls, my code runs them and appends the results, and the model is called again. If it answers with text, the loop ends. In LangGraph this is two nodes and one conditional edge. Everything else, such as memory, approval and limits, is built around that.

### Workflow or agent: how do you decide?
If I can draw the path in advance, I build a workflow. It is cheaper, faster and easier to test. I use an agent when the number and order of steps depends on what it finds. Often the best result is a workflow with an agent in one node.

### How do you stop an agent that never ends?
A limit for super-steps, a limit for model calls and cost, and a timeout. I also look at the reason. Usually a tool returns something the model cannot use, and it tries the same call again and again.

### How do you design a good tool?
A clear name, a description that says when to use it, few parameters with strict types, short results, and errors that explain the repair. Dangerous actions get their own tool, so that I can require approval for exactly this one.
