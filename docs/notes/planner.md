# Plan, execute, replan

A normal tool agent thinks after every result. A planning agent writes the whole plan first, as data. Code then executes it. That gives fewer model calls, steps that run in parallel, and a plan that a person can read before it starts.

## How it works

| Node | Work | Model? |
| - | - | - |
| `plan` | writes steps with `id`, `look_up` and `needs` | yes |
| `schedule` | starts all steps whose needs are done | no |
| `execute` | does one step | no |
| `review` | do the results still fit the plan? | yes |
| `write` | writes the answer | yes |

`needs` is the important field. With it the plan is a graph of its own, and `schedule` can see what may run at the same time.

## Try this

- Experiment 1: four steps start together. The boat trip needs dry weather, but it rains. `review` drops it, adds a workshop, and the sum waits for the new step.
- Experiment 2: without replanning the team pays for a boat trip in the rain. All steps "succeeded", and the result is still wrong.
- Experiment 3: nothing surprising happens, so the plan stays.
- Open **Trace** and compare the four bars of the first round with the sum of their times.

## Common mistakes

- Steps that depend on each other without a reason. Then nothing runs in parallel.
- No limit for the rounds. Here it is `MAX_ROUNDS`.
- Letting the model add numbers. `add_costs` is code.
- Keeping results that were calculated from a dropped step.

## Interview questions

### ReAct or plan-and-execute?
ReAct decides after each result. It is flexible and good for unclear problems, but slow, because each step needs a model call. Plan-and-execute is quicker and cheaper for tasks with known parts, and a person can approve the plan. With replanning it handles surprises too.

### How do you run the steps of a plan in parallel in LangGraph?
Each step lists the ids that it needs. A scheduler node finds the steps that are ready and returns `Command(goto=[Send(...), ...])`. The results go into a dict with a merging reducer. After the super-step the scheduler looks again.

### When do you replan?
When a result makes a later step impossible or useless, not after each step. I keep the good results, change only the rest, and limit how often it may happen.

### How do you find out that a plan is bad?
I test the plan alone, before the execution: are all needed steps there, do the ids exist, is there no circle, is each tool allowed. That is cheap, because most of it is code.
