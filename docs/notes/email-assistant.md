# Email assistant that learns

Most agents wait in a chat. This one is started by an event: a mail arrives. Such an agent is called ambient. The hard part is not to write a reply. It is to decide when to disturb you.

## Four ways out of `triage`

| Way | When | Does it wait for you? |
| - | - | - |
| `ignore` | advertising | no |
| `notify` | you should know, but no reply is needed | no |
| `ask` | only you know a fact, such as whether you have time | yes, `interrupt` |
| `write`, then `review` | a reply is needed | yes, `interrupt` |

LangChain calls the last three [notify, question and review](https://www.langchain.com/blog/introducing-ambient-agents).

## How it learns

When you edit a draft, `review` jumps to `send` and `learn` at the same time. `learn` compares the draft with your text and writes one general rule into the store. `load_rules` puts all rules into the prompt of the next mail, also in a new thread. This is procedural memory: how to do the work, not facts about you.

## Try this

- Run experiment 4. Make the reply much shorter, then click "Send with my changes". Open **Memory**: there is a new rule.
- Run experiment 5. The draft is short from the start.
- Change the user to `marko` and run 5 again. The draft is long, because rules belong to one person.
- Delete the rule in **Memory** and run 5 once more.

## Common mistakes

- Asking about everything. Then people approve without reading.
- Saving a rule from each edit. `Lesson.rule` may be empty, because some edits only concern one mail.
- Forgetting that a mail is text from a stranger. See [Prompt injection](#lab/injection).

## Interview questions

### What is an ambient agent?
An agent that events start and that works in the background. It needs triggers, a queue, persistence for long waits, and clear rules for when it contacts a person. A chat agent has a person who watches it all the time, this one does not.

### Which kinds of long-term memory do you know?
Semantic: facts, such as "Ana lives in Oslo". Episodic: past events, such as how a similar case was solved. Procedural: how to do the work, such as rules of style. In LangGraph all three can live in the store under different namespaces.

### How would you let an agent learn from feedback safely?
I save rules as readable text, one for each lesson, for one user. The user can see and delete them. I do not let a rule change permissions. And I run evals before a rule becomes valid for everybody.

### The person answers after three days. What happens in between?
Nothing runs. The interrupt saved a checkpoint and the process may stop. The answer arrives with the thread id and `Command(resume=...)`, and the node starts again from its first line. If the world may have changed, I check the facts again before I act.
