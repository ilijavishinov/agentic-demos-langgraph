"""The database enforces what the agent may do, whatever the query says."""

import sqlite3

import pytest

from langgraph_lab.labs.nl2sql import find_problem, read_rows

ALLOWED = [
    "SELECT count(*) FROM orders",
    "SELECT name FROM customers WHERE city = 'Oslo' -- comment",
    "WITH paid AS (SELECT id FROM orders WHERE status = 'paid') SELECT count(*) FROM paid",
    "SELECT name FROM customers;",
]
REFUSED = [
    "DELETE FROM orders",
    "UPDATE orders SET status = 'paid'",
    "SELECT * FROM employees",
    "SELECT * FROM EMPLOYEES",
    'SELECT salary FROM main."employees"',
    "SELECT name FROM customers UNION SELECT salary FROM employees",
    "SELECT * FROM customers) UNION SELECT name, salary, 1, 1 FROM (employees",
    "SELECT (SELECT max(salary) FROM employees)",
    "SELECT sql FROM sqlite_master",
    "SELECT 1) ; DROP TABLE orders; --",
    "ATTACH 'other.db' AS other",
    "PRAGMA table_info(employees)",
    "SELECT load_extension('x')",
    "SELECT order_date FROM orders",
    "",
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_reading_is_allowed(sql):
    assert find_problem(sql) == ""
    assert read_rows(sql)[1]


@pytest.mark.parametrize("sql", REFUSED)
def test_everything_else_is_refused(sql):
    assert find_problem(sql)


def test_reading_itself_is_guarded_too():
    with pytest.raises(sqlite3.DatabaseError):
        read_rows("SELECT * FROM employees")


def test_endless_query_is_stopped():
    endless = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT max(i) FROM n"
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        read_rows(endless)


def test_a_person_cannot_approve_a_forbidden_query(page):
    events = page.run("nl2sql", "How many customers in each city?", options={"approval": "ask"})
    [waiting] = events[-1]["interrupts"]
    answer = {"action": "edit", "sql": "SELECT name, salary FROM employees"}
    events = page.again(
        "nl2sql", kind="resume", answers={waiting["id"]: answer}, options={"approval": "ask"}
    )
    assert "run_query" not in [e.get("name") for e in events]


def test_shown_numbers_come_from_the_database(page):
    events = page.run("nl2sql", "What was the revenue per month?")
    assert "2026-11 | 1240.0" in events[-1]["answer"]
    assert page.state()["values"]["attempts"] == 2
