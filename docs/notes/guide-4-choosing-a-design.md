# Choosing a design

Interviewers rarely ask for syntax. They ask: "How would you build this?" This page gives you a way to answer.

## Start small

1. One model call with a good prompt.
2. Add search or tools.
3. A workflow with fixed steps.
4. One agent with tools.
5. Several agents.

Go down the list only when a test shows that the step above is not enough. Each step costs more money, more time and more ways to fail.

## Which multi-agent pattern?

| You need | Pattern |
| - | - |
| Many areas, parallel work, one answer | Supervisor with subagents |
| A conversation that moves through stages | Handoffs |
| Clear categories, one step to choose | Router |
| One agent, much special knowledge | Skills |
| Fixed steps with freedom inside some of them | Own graph with agents as nodes |

## A plan for a design question

Example: "Build an agent that handles refunds."

1. **Goal and limits.** Who uses it, how many cases, what may it cost, what is the worst mistake? Here: paying money to the wrong person.
2. **Path.** Read the request, find the order, check the rules, decide, pay, answer. The path is known, so it is a workflow. The model reads and writes. The rules are code.
3. **State.** Request, order, decision, reason, payment id.
4. **Tools and rights.** Read orders of this customer. Pay up to a limit, with an idempotency key.
5. **People.** Above 50 EUR or when unsure: `interrupt()`.
6. **Failure.** Retry for the network. No double payment. A clear message when a service is down.
7. **Memory.** Checkpointer in Postgres. A store only if earlier cases help.
8. **Test.** 100 old cases with the correct decision. Compare before each release.
9. **Watch.** Trace, cost, share of cases that go to people, share of decisions that people change.

Say the numbers aloud: number of model calls × tokens × price, and the time of the longest path.

## Interview questions

### Tell me about an agent you built.
Use four sentences: the problem, the design and why, the hardest failure and how you found it, the result as a number. For this app: "I built a lab where each LangGraph idea is a running graph. One stream feeds a live trace. The hardest part was that a node restarts on resume, so I made an experiment that shows the double mail." Say only what you did yourself.

### How do you decide between one agent and many?
One first. I split when the context gets too full, when work can run in parallel, or when parts need different rights or owners. Then I compare both on the same test set, with cost and time.

### How do you estimate the cost of an agent?
Calls per run × average tokens in and out × price, separately for each step. In a loop the input grows with every round, because the history is sent again. So long runs cost more than you expect. Prompt caching and short tool results help most.

### Where would you not use an LLM?
Where a rule is enough: calculations, access rights, limits, checks of a format. Also where a mistake cannot be found or undone.
