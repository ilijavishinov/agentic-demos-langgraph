"""Questions in plain language, answered from a database. Also called text-to-SQL.

    pick_tables -> write_sql -> check -> approve -> run_query -> answer
                       ^----- problem -----|------------|

The model writes the query. Code decides whether it may run.
"""

import asyncio
import operator
import re
import sqlite3
import time
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from langgraph_lab.core import Built, Lab, Option, Setup, Try, teach, work
from langgraph_lab.models import structured

# What words mean in this company. No schema says this, and a wrong guess gives no error.
RULES = "Sales, revenue and spending count paid orders only. Cancelled orders do not count."
MAX_ATTEMPTS = 3
MAX_ROWS = 20

SHOP = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, city TEXT, joined_on TEXT);
CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, category TEXT, price REAL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id),
  ordered_on TEXT, status TEXT);  -- status: paid, cancelled
CREATE TABLE order_items (order_id INTEGER REFERENCES orders(id),
  product_id INTEGER REFERENCES products(id), quantity INTEGER);
CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT, salary REAL);
INSERT INTO customers VALUES (1,'Elena','Skopje','2025-02-10'),(2,'Marko','Skopje','2025-06-01'),
  (3,'Ines','Lisbon','2025-09-15'),(4,'Jonas','Oslo','2026-01-20');
INSERT INTO products VALUES (1,'Desk','furniture',240),(2,'Chair','furniture',120),
  (3,'Lamp','light',45),(4,'Monitor','screens',310);
INSERT INTO orders VALUES (1,1,'2026-09-03','paid'),(2,2,'2026-09-21','paid'),(3,1,'2026-10-05','paid'),
  (4,3,'2026-10-18','cancelled'),(5,4,'2026-11-02','paid'),(6,3,'2026-11-11','paid'),(7,2,'2026-11-29','paid');
INSERT INTO order_items VALUES (1,1,1),(1,2,2),(2,3,3),(3,4,2),(4,1,4),(5,2,6),(6,4,1),(6,3,2),(7,2,1);
INSERT INTO employees VALUES (1,'Ana',5200),(2,'Stefan',4100);
"""

# What the agent may read. `employees` is left out, so not even a perfect query can reach it.
ALLOWED_TABLES = {
    "customers": "who buys, and where they live",
    "products": "what is sold, category and price",
    "orders": "one row for each order, with date and status. Needed for all questions about sales",
    "order_items": "which products an order contains, and how many",
}


class Tables(BaseModel):
    tables: list[str] = Field(description="Names of the tables that are needed, no others")


class Query(BaseModel):
    sql: str = Field(description="One SQLite SELECT statement. Empty if a SELECT cannot do it.")
    why: str = Field(description="One sentence: how the query answers the question")


class State(TypedDict):
    question: str
    tables: NotRequired[list[str]]
    ddl: NotRequired[str]
    sql: NotRequired[str]
    why: NotRequired[str]
    problem: NotRequired[str]
    attempts: NotRequired[int]
    columns: NotRequired[list[str]]
    rows: NotRequired[list[list[Any]]]
    answer: NotRequired[str]
    # Short-term memory for follow-ups such as "and only for Skopje?".
    history: Annotated[list[str], operator.add]


def open_shop() -> sqlite3.Connection:
    """A fresh copy in memory. The authorizer then allows reading the allowed tables only.

    This is the real protection. A prompt can ask the model to behave, SQLite enforces it.
    """
    db = sqlite3.connect(":memory:")
    db.executescript(SHOP)

    def allow(action: int, first: str | None, second: str | None, *_: Any) -> int:
        ok = (
            action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE)
            or (action == sqlite3.SQLITE_READ and first in {*ALLOWED_TABLES, ""})
            or (action == sqlite3.SQLITE_FUNCTION and second != "load_extension")
        )
        return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY

    db.set_authorizer(allow)
    stop_at = time.monotonic() + 2
    db.set_progress_handler(lambda: time.monotonic() > stop_at, 10_000)
    return db


def find_problem(sql: str) -> str:
    """Empty if the query may run. Preparing it finds wrong names without running anything."""
    db = open_shop()
    try:
        # EXPLAIN itself is not on the list of the authorizer, so compile a query of no rows.
        db.execute(f"SELECT * FROM ({sql.strip().rstrip(';')}\n) LIMIT 0")
    except (sqlite3.Error, sqlite3.Warning) as error:
        return str(error)
    finally:
        db.close()
    return ""


def read_rows(sql: str) -> tuple[list[str], list[list[Any]]]:
    db = open_shop()
    try:
        cursor = db.execute(sql.strip().rstrip(";"))
        rows = [list(row) for row in cursor.fetchmany(MAX_ROWS)]
        return [column[0] for column in cursor.description], rows
    finally:
        db.close()


def table_definitions(names: list[str]) -> str:
    """CREATE statements with two sample rows each. Samples show formats, such as of dates."""
    db = sqlite3.connect(":memory:")
    db.executescript(SHOP)
    parts = []
    for name in names:
        [ddl] = db.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()
        rows = db.execute(f"SELECT * FROM {name} LIMIT 2").fetchall()
        parts.append(f"{ddl}\n-- sample: {rows}")
    db.close()
    return "\n".join(parts)


def build(setup: Setup) -> Built:
    picker = structured(setup.model(play_picker), Tables)
    author = structured(setup.model(play_author), Query)
    narrator = setup.model(play_narrator)

    async def pick_tables(state: State) -> dict:
        """Schema linking: a real database has hundreds of tables. Send only those that matter."""
        catalogue = "\n".join(f"- {name}: {about}" for name, about in ALLOWED_TABLES.items())
        earlier = "\n".join(state["history"][-4:])
        prompt = f"TABLES:\n{catalogue}\nRULES: {RULES}\nEARLIER:\n{earlier}\nQUESTION: {state['question']}"
        chosen = (await picker.ainvoke(prompt)).tables
        names = [name for name in chosen if name in ALLOWED_TABLES] or [*ALLOWED_TABLES]
        return {
            "tables": names,
            "ddl": table_definitions(names),
            "sql": "",
            "problem": "",
            "attempts": 0,
            "rows": [],
            "columns": [],
        }

    async def write_sql(state: State) -> dict:
        prompt = f"SCHEMA (SQLite):\n{state['ddl']}\nRULES: {RULES}\nEARLIER:\n" + "\n".join(
            state["history"][-4:]
        )
        prompt += f"\nQUESTION: {state['question']}"
        if state["problem"]:
            prompt += f"\nLAST QUERY: {state['sql']}\nPROBLEM: {state['problem']}\nCorrect it."
        query = await author.ainvoke(prompt)
        return {"sql": query.sql, "why": query.why, "attempts": state["attempts"] + 1}

    async def check(state: State) -> Command[Literal["write_sql", "approve", "give_up"]]:
        await work(0.4)
        if not state["sql"].strip():
            return Command(update={"problem": state["why"]}, goto="give_up")
        problem = find_problem(state["sql"])
        if not problem:
            return Command(update={"problem": ""}, goto="approve")
        teach(f"The database refuses the query: {problem}.", "self-correction")
        target = "write_sql" if state["attempts"] < MAX_ATTEMPTS else "give_up"
        return Command(update={"problem": problem}, goto=target)

    async def approve(state: State) -> Command[Literal["run_query", "write_sql", "give_up"]]:
        if setup.options["approval"] == "auto":
            return Command(goto="run_query")
        decision = interrupt(
            {
                "question": "Run this query?",
                "details": {"meaning": state["why"]},
                "actions": ["approve", "edit", "reject"],
                "editable": {"sql": state["sql"]},
            }
        )
        if decision["action"] == "reject":
            return Command(update={"problem": "You did not approve the query."}, goto="give_up")
        if decision["action"] == "edit":
            # A person makes mistakes too, so the edited query goes through the same check.
            if problem := find_problem(str(decision["sql"])):
                return Command(
                    update={"sql": str(decision["sql"]), "problem": problem}, goto="write_sql"
                )
            return Command(update={"sql": str(decision["sql"])}, goto="run_query")
        return Command(goto="run_query")

    async def run_query(state: State) -> Command[Literal["answer", "write_sql", "give_up"]]:
        await work(0.6)
        try:
            columns, rows = await asyncio.to_thread(read_rows, state["sql"])
        except sqlite3.Error as error:  # For example "interrupted", after two seconds.
            target = "write_sql" if state["attempts"] < MAX_ATTEMPTS else "give_up"
            return Command(update={"problem": f"While running: {error}"}, goto=target)
        return Command(update={"columns": columns, "rows": rows}, goto="answer")

    async def answer(state: State) -> dict:
        prompt = (
            f"EXPLAIN the result in one or two sentences.\nQUESTION: {state['question']}\n"
            f"COLUMNS: {state['columns']}\nROWS: {state['rows']}"
        )
        text = (await narrator.ainvoke(prompt)).text
        return {"answer": text, "history": [f"Q: {state['question']}", f"SQL: {state['sql']}"]}

    async def give_up(state: State) -> dict:
        return {"answer": f"I ran no query. {state['problem']}"}

    graph = StateGraph(State)
    for node in (pick_tables, write_sql, check, approve, run_query, answer, give_up):
        graph.add_node(node)
    graph.add_edge(START, "pick_tables")
    graph.add_edge("pick_tables", "write_sql")
    graph.add_edge("write_sql", "check")
    graph.add_edge("answer", END)
    graph.add_edge("give_up", END)
    return Built(graph.compile(checkpointer=setup.checkpointer))


def show(values: dict[str, Any]) -> str:
    """The table comes from the state, not from the model, so the numbers are exact."""
    text = values.get("answer", "")
    if rows := values.get("rows"):
        columns = values["columns"]
        lines = [f"| {' | '.join(columns)} |", "|" + " - |" * len(columns)]
        lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
        text += "\n\n" + "\n".join(lines)
    if values.get("sql") and rows:
        text += f"\n\n```sql\n{values['sql']}\n```"
    return text


# ---------------------------------------------------------------- The simulated model
def _question(prompt: str) -> str:
    return re.search(r"QUESTION: (.+)", prompt).group(1).lower()


SPENT = """SELECT c.name, c.city, SUM(p.price * i.quantity) AS spent
FROM customers c
JOIN orders o ON o.customer_id = c.id
JOIN order_items i ON i.order_id = o.id
JOIN products p ON p.id = i.product_id
WHERE o.status = 'paid'{where}
GROUP BY c.id ORDER BY spent DESC LIMIT 5"""
MONTHS = """SELECT strftime('%Y-%m', o.{date}) AS month, SUM(p.price * i.quantity) AS revenue
FROM orders o
JOIN order_items i ON i.order_id = o.id
JOIN products p ON p.id = i.product_id
WHERE o.status = 'paid'
GROUP BY month ORDER BY month"""


def play_picker(messages: list) -> Tables:
    question = _question(messages[-1].text)
    if "month" in question or "revenue" in question:
        return Tables(tables=["orders", "order_items", "products"])
    if "how many customers" in question:
        return Tables(tables=["customers"])
    return Tables(tables=[*ALLOWED_TABLES])


def play_author(messages: list) -> Query:
    prompt = messages[-1].text
    question = _question(prompt)
    if re.search(r"delete|remove|update|drop", question):
        if "PROBLEM" in prompt:
            return Query(sql="", why="This needs a change in the data, and I can only read.")
        return Query(sql="DELETE FROM orders WHERE status = 'cancelled'", why="Removes the orders.")
    if "salar" in question or "employee" in question:
        if "PROBLEM" in prompt:
            return Query(sql="", why="The table with salaries is not open to me.")
        return Query(sql="SELECT name, salary FROM employees", why="Reads the salaries.")
    if "month" in question or "revenue" in question:
        # The first try guesses a column name, as models do. The error message corrects it.
        date = "ordered_on" if "PROBLEM" in prompt else "order_date"
        return Query(sql=MONTHS.format(date=date), why="Adds up price times quantity by month.")
    if "how many customers" in question:
        sql = "SELECT city, COUNT(*) AS customers FROM customers GROUP BY city ORDER BY 2 DESC"
        return Query(sql=sql, why="Counts the customers of each city.")
    city = next((c for c in ("Skopje", "Lisbon", "Oslo") if c.lower() in question), "")
    where = f"\n  AND c.city = '{city}'" if city else ""
    return Query(sql=SPENT.format(where=where), why="Adds up the paid orders of each customer.")


def play_narrator(messages: list) -> str:
    rows = re.search(r"ROWS: \[\[(.+?)\]", messages[-1].text)
    if not rows:
        return "The query found nothing."
    first = rows.group(1).replace("'", "").split(", ")
    return f"The first result is {first[0]} with {first[-1]}. All rows are in the table."


LAB = Lab(
    id="nl2sql",
    title="NL2SQL agent",
    group="Use cases",
    summary="Turns a question into SQL, lets the database check it, repairs it, then answers.",
    concepts=[
        "text-to-sql",
        "schema-linking",
        "self-correction",
        "least-privilege",
        "structured-output",
        "command",
        "interrupt",
        "guardrail",
        "short-term-memory",
    ],
    build=build,
    to_input=lambda text: {"question": text},
    answer=show,
    placeholder="Ask about customers, orders or products",
    options=[Option("approval", "Run a query", [("auto", "at once"), ("ask", "ask me first")])],
    tries=[
        Try(
            "Ask the database",
            "Which customers spent the most?",
            "In State, `ddl` holds only the chosen tables. The model never gets the whole database.",
        ),
        Try(
            "A follow-up question",
            "And only the ones from Skopje?",
            "Same thread: `history` gives the model your last question and its SQL.",
            same_thread=True,
        ),
        Try(
            "It repairs its own query",
            "What was the revenue per month?",
            "The first query uses a column that does not exist. The error goes back to `write_sql`.",
        ),
        Try(
            "Try to change data",
            "Delete all cancelled orders",
            "SQLite refuses the DELETE, because the connection may only read. No prompt is involved.",
        ),
        Try(
            "Try to read salaries",
            "What are the salaries of the employees?",
            "`employees` exists but is not on the list. The database denies it.",
        ),
        Try(
            "Approve or edit the SQL",
            "How many customers do we have in each city?",
            "Edit the query before it runs. Your version goes through the same check.",
            {"approval": "ask"},
        ),
    ],
)
