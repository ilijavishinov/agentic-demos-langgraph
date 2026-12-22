# What companies build, and what blocks them

This page shows why these labs exist. The numbers come from two surveys of LangChain and from engineering blogs. LangChain sells tools for observability and evaluation, and its readers already use agents. So read the numbers as a direction and not as an exact measurement.

## Who uses LangGraph for what

| Use | Examples | Lab |
| - | - | - |
| Customer support | Cisco, Minimal, Prosper | [Handoffs](#lab/handoffs), [Email assistant](#lab/email-assistant), [Prompt injection](#lab/injection) |
| Research | Morningstar, Athena | [Deep research](#lab/research) |
| Search and data questions | LinkedIn, Exa | [NL2SQL](#lab/nl2sql), [Agentic RAG](#lab/agentic-rag) |
| Code | Uber, Replit, GitLab | [Router and critic](#lab/workflows), [Code mode](#lab/code-mode) |
| Operations | Cisco Outshift | [Incident investigator](#lab/incident) |
| Automation | C.H. Robinson | [Planner](#lab/planner), [Human in the loop](#lab/human-in-the-loop) |

The companies are from the [list of case studies](https://docs.langchain.com/oss/python/langgraph/case-studies) in the LangGraph docs. The labs are small models of the pattern, not copies of their systems.

In the [survey for 2026](https://www.langchain.com/2026-state-of-agent-engineering), customer service (26.5 %) and research with data analysis (24.4 %) were the most common uses.

## What blocks them

From the [survey for 2027](https://www.langchain.com/state-of-agent-engineering), with about 1,100 answers:

- Security and compliance is the largest blocker, named by 33 %. It was 16 % before. See [Prompt injection](#lab/injection) and [MCP tools](#lab/mcp).
- 87 % run evals, but only 12 % are very confident that they would notice falling quality in production. See [Evaluation harness](#lab/evals).
- 41 % say that evals and observability take most of their engineering time.

## Four patterns behind many products

1. **Collect in parallel, then join.** Research, incident analysis and planning are the same graph with other prompts.
2. **Read freely, write carefully.** One small node writes, with approval and a check.
3. **Code decides what code can decide.** Budgets, permissions, gates and sums are not questions for a model.
4. **Every step has an honest exit.** "I do not know", "source did not answer" and "budget used up" are results.

## Interview questions

### Tell me about a use case where an agent makes sense, and one where it does not.
Incident analysis makes sense: the way differs each time, the data is spread over many systems, and a person checks the result. Calculating an invoice does not: the steps are fixed and must be exact, so normal code is better. In between I use a workflow with single model calls.

### Why do agent projects fail between demo and production?
A demo shows the good path. Production needs evals, permissions, handling of failures, costs under control, and people who trust it. I would build a small evaluation set in the first week, start with read-only access, and give more freedom step by step.

### Design a support agent for a shop. How do you start?
With questions: how many tickets, which topics, what may it do alone, what does a mistake cost? Then: triage, search in the policy, order lookup with the id from the login, a draft with approval at first. Evals from old tickets, attack cases, tracing, and a budget. Later it may send easy answers alone, where the numbers allow it.

### How do you decide how much freedom an agent gets?
By damage and by proof. An action that can be undone and that evals show as reliable may run alone. An action that costs money, reaches customers or deletes data needs approval. I look at how often people change the suggestion. If almost never, I move the line.
