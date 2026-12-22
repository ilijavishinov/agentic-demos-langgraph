# Agentic RAG

Plain RAG always searches once and answers with whatever came back. Agentic RAG makes decisions: is a search needed, are the results good enough, should it search again with other words, or should it say "I do not know".

## The decisions

| Node | Question | Way on |
| - | - | - |
| `decide` | Does this need a search? | `retrieve` or `small_talk` |
| `grade` | Do the documents answer the question? | `answer`, `rewrite` or `give_up` |
| `rewrite` | Which words would the documents use? | back to `retrieve` |

The search in this lab compares words, not meaning, and reads the concept texts of this app. In a real system it would be a vector search, a keyword search, or both with a reranker. The graph stays the same.

## Try this

- "Needs better words" asks about "my boss". The notes never use that word. Watch the score before and after `rewrite`.
- "Not in the notes" searches three times and then admits it. An honest "I do not know" is a feature.

## Common mistakes

- No limit on rewriting. Here `MAX_SEARCHES` ends the loop.
- Answering from general knowledge when the documents say nothing. The prompt says "from these notes only", and the graph has its own exit for this case.
- Judging only the final answer. When it is wrong, you must know whether the search or the writing failed.

## Interview questions

### What makes RAG agentic?
The model controls the search. It can skip it, judge the results, change the query, use another source, or stop. Plain RAG is a fixed chain. The price is more model calls and more latency, so I use it when questions are varied or need several steps.

### How do you evaluate a RAG system?
In two parts. Retrieval: is the right document among the first k (recall at k). Answer: is every statement supported by the documents (faithfulness), and does it answer the question. The split tells me what to repair.

### The search finds the right document but the answer is wrong. What do you check?
The trace first: what exactly was in the prompt. Often the important sentence was cut off by chunking, or it is hidden between many other documents. Then I use fewer and better documents, a reranker, and quotes with sources.

### When would you not use RAG?
When all the material fits into the prompt and rarely changes, and prompt caching makes that cheap. When the question needs an exact number from a table, because then SQL is better. When the task needs a skill or a style and not facts.
