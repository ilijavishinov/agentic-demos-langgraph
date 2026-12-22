# Router and critic loop

Three workflow patterns in one graph. In a workflow your code decides the path. The model only fills in the steps.

| Pattern | Here | Use it when |
| - | - | - |
| Routing | `classify` chooses email or post | inputs differ and need different handling |
| Prompt chaining | outline, then draft | a task has clear stages |
| Evaluator and optimizer | `criticise` sends the draft back | you can say what "good" means |

Two more patterns are in other labs: parallel branches in "State and reducers", and orchestrator with workers in "Deep research agent".

## Structured output

`classify` must return `email` or `post`, not a sentence about it. A Pydantic model describes the form. The program can then use the answer in an `if`.

```python
class Route(BaseModel):
    kind: Literal["email", "post"]
    topic: str
```

The schema guarantees the form, not the truth. `kind` is always one of two values, but it can be the wrong one.

## A loop needs two exits

The good exit: the score is high enough. The safe exit: few super-steps are left. Set the bar to 11 and see the second one work. Without it this run would end with a `GraphRecursionError`, and the best draft would be lost.

## Common mistakes

- A critic without criteria. "Is this good?" gives random scores. Ask for concrete points.
- State from the last request. On the same thread the old draft is still there, so `classify` resets it.

## Interview questions

### Which workflow patterns do you know?
Prompt chaining, routing, parallel branches, orchestrator with workers, and evaluator with optimizer. An agent is the step after them: the model itself chooses the next action. I start with the simplest pattern that solves the task.

### When is an evaluator loop worth its cost?
When there are clear criteria and when feedback really improves the result. I measure it: the score after one, two and three rounds. If the second round adds little, I leave the loop out. If code can check the result, I use code and not a second model.

### Conditional edge or `Command`: what is the difference?
A conditional edge is a function that only chooses the next node. `Command` is returned by a node and does both: it updates the state and chooses. I use `Command` when the decision and the update belong together, for example in a handoff. Do not mix it with a static edge from the same node, because then both targets run.

### How do you force a model to return valid JSON?
With structured output of the provider, which limits the generation to a schema, or with a strict tool. I still handle refusals and answers that were cut off. Checking the values, for example whether an id exists, stays my task.
