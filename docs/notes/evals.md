# Evaluation harness

You change one sentence in a prompt. Is the agent better now? Reading three answers does not tell you. This graph does what a test pipeline does: it runs 9 cases with the current and with the new version, grades 18 answers, and decides.

## How it works

1. `prepare` sends each case with each version to `run_case`, in parallel.
2. `run_case` grades with code first: does the answer contain "30 days"? Then a judge model decides what code cannot: is every claim supported by the policy?
3. `compare` lists what got better and what got worse, case by case.
4. `gate` is plain code: nothing that works today may break, and the total must rise.

## Try this

- Experiment 1: "Answer in one sentence" raises the score from 6 to 7 of 9. It is still blocked, because two cases that customers use today break.
- Experiment 2: a better instruction reaches 9 of 9.
- Experiment 3: "You are a world-class expert" changes nothing.
- Write your own instructions. In the simulated mode only some words have an effect, such as "short", "every part" and "do not know". With a real model you test the real thing.

## With a real model

The table looks different, because the simulated model is made to fail in a clear way. With Claude Opus 5.6 (22 December 2026) the current prompt passed 8 of 9 cases in one run and 7 of 9 in the next, although nothing had changed. The short prompt of experiment 1 passed all 9 and was released. Two lessons: the result depends on the model, and one run for each case is not enough for a gate that you trust.

## Offline and online

| | Offline | Online |
| - | - | - |
| When | before the release | with real users |
| Data | fixed cases | a sample of traces |
| Finds | things that broke | things that you did not think of |

They belong together: a bad trace from production becomes a new offline case.

## Common mistakes

- Only the average. Look at each case that changed.
- A judge for things that code can check.
- One run for each case. Real models vary, so repeat important cases.
- Test cases that only you invented. Take them from real conversations.

## Interview questions

### How do you evaluate an agent?
On three levels. The result: did it solve the task? The way: did it use the right tools, how many steps, what cost? The parts: is the router or the search correct alone? I start with 20 to 50 real cases, grade with code where possible, and use a judge for the rest.

### How do you know that an LLM judge is right?
I grade a sample by hand and compare. If they disagree, I make the question narrower. A judge gets one yes or no question, the source text, and must give a reason. I repeat the comparison when I change the judge model.

### What is the trajectory of an agent, and why evaluate it?
The list of steps and tool calls. An answer can be right by luck, or right but with ten useless calls. But I do not demand one exact path, because several can be good. I check rules, such as "never sends before it has looked up the address".

### How do you notice in production that quality falls?
Judges on a sample of traces, signals from users such as corrections and repeated questions, and technical numbers such as errors, steps and cost. In a [survey by LangChain](https://www.langchain.com/state-of-agent-engineering) only 12 % were very confident that they would detect a regression in production.

### Which changes need the evals?
Every change that can change behaviour: prompt, model version, tool description, search index, and settings. Tool descriptions are often forgotten.
