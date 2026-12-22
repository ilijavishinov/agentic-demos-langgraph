# Middleware and guardrails

`create_agent` builds the agent loop. Middleware adds rules to it without changing the loop: hide personal data, limit calls, ask before a tool runs, make the history shorter.

## The hooks

| Hook | When | Example |
| - | - | - |
| `before_agent`, `after_agent` | once per run | load memories, final check |
| `before_model`, `after_model` | around each model call, as a node | trim messages, check the answer |
| `wrap_model_call` | stands around the call | retry, fallback model, cache |
| `wrap_tool_call` | stands around a tool | log, refuse, retry |

The `before` and `after` hooks become nodes, so you see them in the map. The `wrap` hooks do not. They are functions around the call.

`before` hooks run in the order of the list, `after` hooks in reverse. The first `wrap` hook is the outermost.

## In this lab

- `PIIMiddleware` replaces the address before the model sees it. Open the model call in Trace and look.
- `ModelCallLimitMiddleware` ends the run with a clear message.
- `HumanInTheLoopMiddleware` pauses only for `send_message`. Reading is free, writing needs approval.

## Guardrails

Use fixed rules first: patterns, lists, limits. They are fast and always the same. Use a second model for questions of meaning, such as "is this medical advice?". Put them at three places: input, tool calls, output. The tool call is the most important one, because there something happens in the world.

## Common mistakes

- A guardrail only on the last answer. By then the tool has already acted.
- Believing that a filter finds everything. A pattern for mail addresses misses "elena at example dot com".
- Hiding personal data from the model but writing it to the logs or traces.

## Interview questions

### What is middleware in LangChain agents?
Code that hooks into the agent loop at fixed points. It can read and change the state, change the request, or jump to the end. So I can combine rules such as approval, limits, summaries and data protection, and use them again in other agents.

### Where do you put guardrails?
At the input, before each tool call and at the output. Tools get the strongest ones, because they have real effects: small rights, checked arguments, approval for what cannot be undone. Rules in the prompt are not a guardrail.

### `create_agent` or your own `StateGraph`?
`create_agent` for a normal tool loop. It is tested, and middleware covers most needs. An own graph when the flow is not a simple loop: fixed steps before and after, parallel branches, several agents. An agent can then be one node in it.

### How do you defend against prompt injection?
I assume that it can succeed. So an agent that reads outside text gets no dangerous tools, or a person approves them. Data and instructions are kept apart in the prompt, the rights are those of the user, and outgoing actions are limited to known targets. Filters help, but they are only one layer.
