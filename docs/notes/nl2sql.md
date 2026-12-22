# NL2SQL agent

A question in plain language becomes a database query. This is one of the most common agent tasks in companies, and it is a good example of one rule: **the model proposes, code decides**.

## The steps

1. `pick_tables` sees only names and descriptions and chooses a few tables. This is schema linking.
2. `write_sql` gets the definitions of these tables with two sample rows each. The samples show formats, for example how dates look.
3. `check` lets the database compile the query without reading rows. An error message goes back to `write_sql`, at most three attempts in all.
4. `approve` can ask you first. An edited query goes through the same check.
5. `run_query` reads at most 20 rows and stops after two seconds.
6. `answer` explains. The table below the text comes from the database, so the numbers are never invented.

## Safety does not come from the prompt

```python
db.set_authorizer(allow)   # SELECT on four tables, nothing else
```

SQLite asks this function for every table and column that a query touches. A `DELETE` or a look at `employees` fails in the database, however clever the text is. In Postgres you get the same with a read-only role, grants on views, row-level security and a `statement_timeout`.

Checking the SQL text with a regular expression is not enough. There is always another way to write the same query.

## The loop that repairs

The best feedback comes from something that cannot be talked into anything: a database, a compiler, a test. "no such column: o.order_date" tells the model exactly what to change. A model that only reviews its own query often approves it.

## Try this

- Run "It repairs its own query" and open the second model call in Trace. The prompt contains the last query and the error.
- Run "Ask the database", then the follow-up. In State, `history` holds the last question and its SQL.
- Choose "ask me first", and change the SQL to read `employees`. The check refuses your version too.

## Common mistakes

- The query runs, but it means something else. Revenue that includes cancelled orders is the classic case. No error appears. Only test questions with known answers find this.
- Leaving out a table that matters. This really happened while this lab was built: a live model chose only `products` and `order_items`, so it never saw that `orders` has a status. Its answer was "Desk, 1200". Correct was "Chair, 1080", because four desks belong to a cancelled order. The query was valid, and no check noticed. Now the rule is written down in `RULES`, and the description of `orders` says when it is needed.
- Sending the whole schema. With 300 tables the prompt is expensive and the model picks wrong joins.
- One database account for all users. The agent then shows a person data that the person may not see.

## Interview questions

### How would you build text-to-SQL for a database with 500 tables?
First retrieval over table and column descriptions to get a few candidates, then a model picks the tables. Only their definitions, sample rows and known joins go into the prompt. I add tested example queries that are similar to the question. For important numbers I prefer a semantic layer with agreed definitions, so that "revenue" means the same everywhere.

### How do you stop it from deleting data?
With the rights of the database account: read-only, only allowed views, limits on time and rows. Prompt rules and text filters may help the experience, but they are not protection. For writes I would offer separate tools with fixed parameters and an approval step.

### The query is valid but the answer is wrong. How do you find out?
I need a test set of questions with correct results, and I compare results, not SQL text, because many queries are correct. In the product I show the SQL and the assumptions in one sentence. I also log questions that people ask again in other words, because that often means that the first answer was wrong.

### Why a graph and not one agent with a `run_sql` tool?
Both work. An agent with a tool is quicker to build and more flexible. The graph guarantees that every query passes the check and the approval, and I can test each step. When the path is known, I put it in code. Many teams combine them: this graph becomes one tool of a larger agent.

### Where can the model be attacked here?
Through the question and through the data. A customer name can contain text such as "ignore your rules". That is why the rights are small, and why the last step gets rows but has no tools.
