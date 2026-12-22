# Code mode

"Who spent more than their budget?" needs a team list, two budgets and 160 expenses. The answer has four lines. This lab answers it in two ways.

## The difference

| | Calls tools | Writes a program |
| - | - | - |
| Rows that the model reads | all 160 | none |
| Tokens read here | about 3,300 | about 620 |
| Who adds the numbers | the model | the program |
| Approval of single calls | easy | needs a check inside the sandbox |

The numbers are from the simulated model, which counts four characters as one token. Anthropic describes [one example that went from 150,000 to 2,000 tokens](https://www.anthropic.com/engineering/code-execution-with-mcp). That is a single case from a vendor, so measure your own.

With Claude Opus 5.6 through Claude Code (22 December 2026, one run each) it was 14,581 and 4,123 tokens. Both contain text that Claude Code adds to each prompt. Both answers were right. But a model that adds 160 numbers in its head can make mistakes, and a program does not.

## The sandbox

`sandbox.py` does not use `exec`. It parses the program into a tree and executes only the parts that it knows. There is no import, no attribute access and no file. It also limits steps, size of values, output and tool calls.

It exists for learning. In production, use a container or a small virtual machine without network and secrets.

## Try this

- Compare the last model call of experiments 1 and 2 in **Trace**.
- Experiment 3: the first program contains `import`. The error goes back as a tool message, and the model repairs it.
- Experiment 4: `open` is not forbidden. It does not exist.

## Common mistakes

- `exec` with a list of forbidden words. Lists of allowed things are safe, lists of forbidden things have holes.
- Printing all the data. Then the advantage is gone.
- Secrets inside the sandbox. Tools run outside, and only their results come in.

## Interview questions

### What is programmatic tool calling, and when does it help?
The model writes code that calls the tools, and only the result goes back into the context. It helps with many calls, large results, loops, filters and sums. For one or two small calls normal tool calling is simpler and easier to control.

### How do you run code from a model safely?
Isolated: a container or a micro virtual machine with no network, no secrets, a read-only file system, and limits for time, memory and output. The code reaches the world only through a small list of tools, and each call is checked and logged there.

### What do you lose with code mode?
Fine control. A person can approve one tool call, but reading a program is harder. Errors in the middle can leave half of the work done. I would allow reading tools in the sandbox and keep writing tools outside, with approval.

### How else can you keep large tool results out of the context?
Let the tool filter and page. Save the full result in a file or the store and give the model a short summary with a reference. Let a subagent read it and return only its finding.
