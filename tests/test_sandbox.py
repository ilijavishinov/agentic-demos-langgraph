"""The sandbox runs code from a model, so most tests here try to break it."""

import asyncio
import time

import pytest

from langgraph_lab.sandbox import Sandbox, SandboxError

DATA = {"Ana": [10, 20], "Bo": [5]}


async def costs(name: str) -> list[int]:
    return DATA[name]


async def nothing() -> None:
    return None


def run(source: str) -> str:
    return asyncio.run(Sandbox({"costs": costs, "nothing": nothing}).run(source))


@pytest.mark.parametrize(
    ("source", "output"),
    [
        ("print(1 + 2 * 3, 7 // 2, 7 % 2, -1)", "7 3 1 -1"),
        ("total = 0\nfor n in ['Ana', 'Bo']:\n    total += sum(costs(n))\nprint(total)", "35"),
        ("print(sorted([3, 1, 2], reverse=True)[:2])", "[3, 2]"),
        (
            "x = {'a': 1}\nx['b'] = 2\nfor k, v in x.items():\n    print(f'{k}={v:.2f}')",
            "a=1.00\nb=2.00",
        ),
        ("print([a * b for a in range(3) for b in range(3) if a and b])", "[1, 2, 2, 4]"),
        (
            "print({k: len(k) for k in ['x', 'yy']}, 1 < 2 < 3, not 0)",
            "{'x': 1, 'yy': 2} True True",
        ),
        ("print('big' if 5 > 3 else 'small', nothing() is None)", "big True"),
        (
            "for i in range(9):\n    if i == 1:\n        continue\n    if i == 3:\n        break\n    print(i)",
            "0\n2",
        ),
        ("a = [1]\nfor x in a:\n    a.append(x)\nprint(a)", "[1, 1]"),
        ("x = 5\ny = [x for x in range(2)]\nprint(x)", "5"),
        ("print(0 or 'b', 1 and 'c', '' or 0)", "b c 0"),
    ],
)
def test_normal_programs_work(source, output):
    assert run(source) == output


@pytest.mark.parametrize(
    "source",
    [
        "import os",
        "from os import path",
        "open('/etc/passwd')",
        "__import__('os')",
        "eval('1')",
        "print(().__class__)",
        "print(''.__class__.__mro__)",
        "x = costs\nx.__globals__",
        "print(costs.__globals__)",
        "print(print)",
        "print(__builtins__)",
        "'{0.__class__}'.format(1)",
        "def f(): pass",
        "f = lambda: 1",
        "class A: pass",
        "while True: pass",
        "try:\n    x = 1\nexcept Exception:\n    pass",
        "print = 5",
        "costs = 5",
        "global x",
        "del x",
        "with costs('Ana') as x: pass",
        "x = (y := 1)",
        "print(*[1])",
        "print(b'x')",
        "await costs('Ana')",
        "exec('x = 1')",
        "getattr(1, 'real')",
        "[].__init__()",
        "print(f'{costs.__name__}')",
        "print(1, sep='x')",
        "@costs\nx = 1",
    ],
)
def test_ways_out_are_closed(source):
    with pytest.raises(SandboxError):
        run(source)


@pytest.mark.parametrize(
    "source",
    [
        "print(2 ** 999999999)",
        "x = 'a' * 999999999",
        "x = [0] * 999999999",
        "x = 'a'\nfor i in range(100):\n    x = x + x",
        "x = [1]\nfor i in range(100):\n    x = [x, x]\nprint(x)",
        "x = [1]\nx.append(x)\nprint(x)",
        "x = {}\nx['me'] = x",
        "x = 9\nfor i in range(100):\n    x = x * x",
        "for a in range(9000):\n    for b in range(9000):\n        pass",
        "range(10 ** 9)",
        "x = range(999999999)",
        "print('%999999999d' % 1)",
        "print(f'{1:999999999}')",
        "for i in range(9000):\n    print('hello')",
        "for i in range(500):\n    costs('Ana')",
        "x = " + "(" * 150 + "1" + ")" * 150 + "\n" + "y = " + "-" * 3000 + "1",
        "x = [i for i in range(9000) for j in range(9000)]",
        "x = '" + "a" * 5000 + "'",
        "print(sum([[1], [2]], []))",
    ],
)
def test_programs_cannot_use_up_the_computer(source):
    start = time.monotonic()
    with pytest.raises(SandboxError):
        run(source)
    assert time.monotonic() - start < 3


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("x = 1\nprint(y)", "Line 2: there is no name 'y'"),
        ("print(1 / 0)", "Line 1: ZeroDivisionError"),
        ("x = {}\nprint(x['a'])", "Line 2: KeyError"),
        ("costs('Nobody')", "Line 1: KeyError"),
        ("x = (", "Line 1"),
        ("break", "only work in a loop"),
    ],
)
def test_errors_help_the_model_to_repair_its_program(source, message):
    with pytest.raises(SandboxError, match=message):
        run(source)


def test_a_program_cannot_change_the_data_behind_a_tool():
    assert run("x = costs('Ana')\nx.append(99)\nprint(x)") == "[10, 20, 99]"
    assert DATA["Ana"] == [10, 20]
