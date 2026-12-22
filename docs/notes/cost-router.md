# Cost control

Most questions are easy. A strong model can answer them, but a small one can too, for a fraction of the price. This graph tries the cheapest way first.

## The ways

1. `check_budget`: is there money left for this thread?
2. `small_model`: has a node cache. The same question in other letters does not start it again.
3. `settle`: adds the price, but only if the model really ran.
4. `big_model`: only when the small model says that it is unsure.
5. If the big model is down: two attempts, then the short answer with an honest note.

Prices in the code are from 10 December 2026, for a million tokens: Claude Haiku 5.5 $0.10 in and $0.50 out, Claude Opus 5.6 $4 in and $20 out. Check them again before you calculate with them.

The price is an estimate: it counts all input tokens at the full price, also those from the prompt cache. With the Claude Code login it is too high, because Claude Code adds its own text to each prompt.

## The trap in the cache

LangGraph saves the whole update of a node. If `small_model` wrote its price into `spent`, each hit would add the price again, although no model ran. So it writes a bill with the id of its run. `settle` compares this id with the current run.

## Try this

- Run 1, then 2. The bar of `small_model` in **Trace** is hollow: the result came from the cache. It is kept for 10 minutes.
- Run 3 and look at the price. Nearly all of it is the big model.
- Run 4. Look at the attempts in **Trace**.
- Run 5, then 6. The budget belongs to the thread, so a new thread starts at zero. A real product counts for each customer.

## Common mistakes

- A key function that needs a full state. LangGraph calls it with an empty one when it draws the graph.
- A cache key without the user, when the answer depends on the user.
- Believing the small model when it says "sure". Measure it with [evals](#lab/evals).
- A silent fallback. Then quality falls and nobody knows why.
- Forgetting the prompt cache of the provider. It is often the first and easiest saving.

## Interview questions

### Your agent is too expensive. What do you do?
I measure first: cost for each solved task, split by node. Then the free things: prompt caching, shorter context, fewer tools, fewer useless loops. Then trade-offs: a smaller model or less thinking for simple nodes. After each step I run the evals. The cost of a task matters, not of a call. A cheap model that needs three attempts is not cheap.

### Which kinds of cache are there in an LLM application?
The prompt cache of the provider makes a repeated start of the prompt cheaper. A node cache saves the result of a step. A semantic cache finds similar questions with embeddings, with the risk of a wrong match. A checkpoint is not a cache: it is the progress of one thread.

### Router or cascade?
A router chooses the model before the first call. It is quick, but it must judge a question that nobody has tried yet. A cascade lets the small model try and hands over if needed. Hard questions then pay twice and wait longer. I compare both with one good model at a lower effort, because that is simpler.

### The provider has an outage. What does your agent do?
A few retries with growing pauses, because most problems are short. Then a fallback: another model, a cached answer, or an honest message. Long runs stop at a checkpoint and continue later. I test the fallback regularly, since prompts behave differently on another model.
