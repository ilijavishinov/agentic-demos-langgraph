# Incident investigator

An alert arrives. The agent has to find the cause, and it must not make things worse. The graph separates the two: many nodes look, one node changes something, and between them stands a person.

## How it works

1. `suspect` names several causes, each with the source that can prove it wrong.
2. `investigate` runs once for each cause, in parallel through `Send`. It only reads.
3. `weigh` compares the evidence. Without proof it starts a second round with other sources.
4. `approve` asks you. `repair` acts and checks the effect.

## Why `weigh` has `defer=True`

Experiment 3 lets the status page hang. After 3 seconds the timeout stops it, and the error handler sends the theory to `second_source`. This branch now takes one super-step more than the others. Without `defer`, `weigh` would run twice: first with two rows, and again with three. A deferred node waits until no task is due, so it runs once and sees everything.

An error handler alone does not need this. It finishes in the same super-step as the node that failed.

## Try this

- Experiment 1: 340 requests wait for the database, so it looks guilty. The CPU is at 22 %, which speaks against it. The deploy that cut the connection pool explains both.
- Experiment 2: all first theories are wrong. Watch the second round in the map. A real model may think of the certificate at once and need only one round.
- Experiment 3: watch the branch through `second_source`. A source without any replacement gets the result "unclear", which is better than a guess.
- Reject the repair. The report still contains the cause.

## Common mistakes

- Only collecting facts that support the first idea.
- Treating "no answer" as "everything is fine".
- Repairing without checking afterwards.

## Interview questions

### How would you design an agent that investigates incidents?
Triage first, then several hypotheses in parallel, each with read-only access to one source and a short timeout. Then a step that weighs evidence for and against, with a limit for the rounds. A repair is a separate step with approval, a check afterwards, and a way back. [AWS describes a similar design](https://aws.amazon.com/blogs/devops/how-aws-devops-agent-uses-multi-agent-reasoning-to-find-root-causes/).

### One of five parallel agents hangs. What do you do?
A timeout for each one, and an error handler that asks another source or writes "no answer" into the state. The final step works with four results and says what is missing. I would not let one slow source block the whole answer.

### What does `defer` do?
It delays a node until no other task is due. I use it to join branches of different length. For branches of equal length from `Send`, a normal edge is enough, because all of them end in the same super-step.

### When may an agent repair something without asking?
When the action is easy to undo, small in effect, and evals show that the agent chooses it correctly. For example restarting one of many workers. I would start with approval for everything, measure how often people agree, and then allow single actions.
