# MCP tools

The Model Context Protocol is a standard between an application and programs that offer tools. The two servers in this lab (`mcp_servers/shop.py` and `mcp_servers/calendar.py`) know nothing about LangGraph. Every MCP client can use them.

## How it works

1. `connect` opens a session and asks each server for its tools. The prefix `shop_` or `calendar_` shows where a tool comes from.
2. `agent` gives the definitions to the model like any other tools.
3. `act` opens a session again and calls the tool on the server.

The connection is not in the state, because a checkpoint can only hold data. After a pause another process may continue, and it needs its own connection.

## The cost of many tools

Every definition is part of every model call. The 16 tools here are about 1,100 tokens each time. With tool search the agent starts with one tool, describes its need, and gets about 250 tokens of definitions. The price is one more model call. For 16 small tools that is not worth it. For hundreds of tools it is.

## Try this

- Compare experiments 1 and 2 in **Steps**.
- Experiment 3 starts both servers as own programs. Open **Trace**: `connect` and `act` take longer.
- Experiment 4 pauses before it writes to the calendar. MCP has no approval of its own. The list `READ_ONLY` in the code decides.
- Experiment 5: the server refuses. The error becomes a tool message, so the agent can explain it.

## Common mistakes

- Trusting the hints of a server. `readOnlyHint` is a claim. Keep your own list.
- Connecting to unknown servers. Tool descriptions go into your prompt, so they can contain an injection.
- Starting a new process for each call when a long session would do.

`langchain.mcp` is in beta (December 2026), so names may change.

## Interview questions

### What is MCP, and what problem does it solve?
A protocol between applications and tools. Without it, each of M applications needs its own connector for each of N systems. With it, each system has one server and each application one client. A server offers tools, resources and prompts, over stdio on the same machine or over HTTP.

### What is the difference between MCP and tool calling?
Tool calling is how a model says which function it wants. MCP is how the application finds and reaches that function. The model does not know whether a tool comes from MCP.

### Your agent has 300 tools. What do you do?
Tool search, or groups of tools that a router chooses. Fewer definitions save tokens, and the model chooses better among few tools. I also ask whether some tools can be one tool with a parameter.

### Which risks do you see with MCP servers?
Injection through descriptions and results, too many permissions, stolen tokens, and servers that change later. I use known servers with fixed versions, minimal scopes for each user, my own list of allowed tools, approval for writes, and a log of all calls.
