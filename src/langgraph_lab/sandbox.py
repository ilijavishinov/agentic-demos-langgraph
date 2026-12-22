"""Runs a small part of Python that a model wrote, without giving it Python.

The program is parsed into a tree, and this file walks the tree. Only what is listed here works:
there is no import, no attribute access, no function definition, and no way to reach an object that
was not handed in. Everything has a limit, so no program can use up the time or the memory.

This is made for learning. Products run real code in a container or a small virtual machine
without network and secrets, and talk to it through the same narrow door: a list of tools.
"""

from __future__ import annotations

import ast
import copy
import operator
import re
from collections.abc import Awaitable, Callable
from typing import Any

MAX_SOURCE = 4_000  # characters
MAX_STEPS = 60_000  # visited nodes of the tree
MAX_SIZE = 20_000  # parts of one value, counted through all levels
MAX_WORK = 3_000_000  # all size checks together
MAX_NUMBER = 10**15
MAX_OUTPUT = 4_000  # characters
MAX_TOOL_CALLS = 100

HELP = """The program is a small part of Python: assignments, for, if, comprehensions, f-strings, \
lists, dicts, numbers and text. Available functions: print, len, sum, min, max, sorted, round, \
range, abs, int, float, str, list, and the tools below. Available methods: list.append, dict.get, \
dict.items, dict.keys, dict.values, str.lower, str.upper, str.strip, str.startswith, str.endswith. \
There is no import, def, lambda, while, try, class or **. Do not write await. \
Only what you print comes back."""

BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
COMPARE = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
METHODS: dict[type, set[str]] = {
    list: {"append"},
    dict: {"get", "items", "keys", "values"},
    str: {"lower", "upper", "strip", "startswith", "endswith"},
}
FORMAT = re.compile(r"[<>^]?\d{0,2},?(\.\d)?[df%]?")
# What a wrong program can cause. Any other exception is a mistake in this file.
MISTAKES = (ArithmeticError, LookupError, TypeError, ValueError)
Tool = Callable[..., Awaitable[Any]]


class SandboxError(Exception):
    """The program did something that is not allowed, or it has a mistake."""


class _Next(Exception):
    """`continue`"""


class _Stop(Exception):
    """`break`"""


def _numbers(*values: Any) -> bool:
    return all(type(v) in (int, float, bool) for v in values)


class Sandbox:
    def __init__(self, tools: dict[str, Tool]) -> None:
        self.tools = tools
        self.names: dict[str, Any] = {}
        self.output: list[str] = []
        self.steps = self.work = self.calls = 0
        self.functions: dict[str, Callable[..., Any]] = {
            "print": self._print,
            "len": len,
            "sum": self._sum,
            "min": min,
            "max": max,
            "sorted": self._sorted,
            "round": round,
            "range": self._range,
            "abs": abs,
            "int": int,
            "float": float,
            "str": str,
            "list": list,
        }

    async def run(self, source: str) -> str:
        """Runs the program and returns what it printed."""
        if len(source) > MAX_SOURCE:
            raise SandboxError(f"The program is longer than {MAX_SOURCE} characters.")
        try:
            tree = ast.parse(source)
            await self._block(tree.body)
        except SandboxError:
            raise
        except SyntaxError as error:
            raise SandboxError(f"Line {error.lineno}: {error.msg}") from None
        except (_Next, _Stop):
            raise SandboxError("break and continue only work in a loop.") from None
        except (RecursionError, MemoryError):
            raise SandboxError("The program is nested too deeply.") from None
        return "\n".join(self.output)

    # ------------------------------------------------------------ Limits
    def _checked(self, value: Any) -> Any:
        """Refuses a value that is too large. A list in a list in a list counts in full."""
        size, waiting = 0, [value]
        while waiting:
            item = waiting.pop()
            size += 1
            if type(item) is str:
                size += len(item) // 100
            elif type(item) is int:
                if abs(item) > MAX_NUMBER:
                    raise SandboxError("A number is too large.")
            elif isinstance(item, dict):
                waiting.extend(item.keys())
                waiting.extend(item.values())
            elif isinstance(item, list | tuple | set):
                waiting.extend(item)
            if size + len(waiting) > MAX_SIZE:
                raise SandboxError("A value is too large.")
        self.work += size
        if self.work > MAX_WORK:
            raise SandboxError("The program needs too much memory.")
        return value

    def _print(self, *values: Any) -> None:
        self.output.append(" ".join(str(v) for v in values))
        if sum(len(line) + 1 for line in self.output[-50:]) > MAX_OUTPUT or len(self.output) > 500:
            raise SandboxError(f"Too much output. Print less than {MAX_OUTPUT} characters.")

    @staticmethod
    def _sum(values: Any) -> Any:
        values = list(values)
        if not _numbers(*values):
            raise SandboxError("sum works with numbers only.")
        return sum(values)

    @staticmethod
    def _sorted(values: Any, reverse: bool = False) -> list[Any]:
        return sorted(values, reverse=reverse)

    @staticmethod
    def _range(*limits: int) -> list[int]:
        numbers = range(*limits)
        if len(numbers) > MAX_SIZE // 2:
            raise SandboxError("The range is too long.")
        return list(numbers)

    # ------------------------------------------------------------ Statements
    async def _block(self, body: list[ast.stmt]) -> None:
        for statement in body:
            try:
                await self._statement(statement)
            except (SandboxError, _Next, _Stop, RecursionError, MemoryError):
                raise
            except MISTAKES as error:
                text = f"Line {statement.lineno}: {type(error).__name__}: {error}"
                raise SandboxError(text) from None

    async def _statement(self, node: ast.stmt) -> None:
        self._step(node)
        match node:
            case ast.Expr():
                await self._value(node.value)
            case ast.Assign():
                value = await self._value(node.value)
                for target in node.targets:
                    await self._assign(target, value)
            case ast.AugAssign():
                old = await self._value(node.target)
                new = self._binary(node, node.op, old, await self._value(node.value))
                await self._assign(node.target, new)
            case ast.If():
                await self._block(node.body if await self._value(node.test) else node.orelse)
            case ast.For():
                if node.orelse:
                    self._refuse(node, "for with else")
                for item in self._items(await self._value(node.iter)):
                    self._step(node)
                    await self._assign(node.target, item)
                    try:
                        await self._block(node.body)
                    except _Next:
                        continue
                    except _Stop:
                        break
            case ast.Continue():
                raise _Next
            case ast.Break():
                raise _Stop
            case ast.Pass():
                pass
            case _:
                self._refuse(node)

    async def _assign(self, target: ast.expr, value: Any) -> None:
        match target:
            case ast.Name():
                if target.id in self.functions or target.id in self.tools:
                    raise SandboxError(f"Line {target.lineno}: {target.id} is a function.")
                self.names[target.id] = value
            case ast.Tuple() | ast.List():
                values = self._items(value)
                if len(values) != len(target.elts):
                    raise SandboxError(f"Line {target.lineno}: the number of values differs.")
                for part, item in zip(target.elts, values, strict=True):
                    await self._assign(part, item)
            case ast.Subscript():
                holder = await self._value(target.value)
                if type(holder) not in (list, dict):
                    self._refuse(target)
                holder[await self._value(target.slice)] = value
                self._checked(holder)
            case _:
                self._refuse(target)

    # ------------------------------------------------------------ Expressions
    async def _value(self, node: ast.expr) -> Any:
        self._step(node)
        match node:
            case ast.Constant():
                if type(node.value) not in (int, float, str, bool, type(None)):
                    self._refuse(node)
                return self._checked(node.value)
            case ast.Name():
                if node.id not in self.names:
                    raise SandboxError(f"Line {node.lineno}: there is no name {node.id!r} here.")
                return self.names[node.id]
            case ast.List():
                return self._checked([await self._value(e) for e in node.elts])
            case ast.Tuple():
                return self._checked(tuple([await self._value(e) for e in node.elts]))
            case ast.Set():
                return self._checked({await self._value(e) for e in node.elts})
            case ast.Dict():
                if None in node.keys:
                    self._refuse(node, "**")
                pairs = zip(node.keys, node.values, strict=True)
                return self._checked({await self._value(k): await self._value(v) for k, v in pairs})
            case ast.BinOp():
                left = await self._value(node.left)
                return self._binary(node, node.op, left, await self._value(node.right))
            case ast.BoolOp():
                value = None
                for part in node.values:
                    value = await self._value(part)
                    if bool(value) is isinstance(node.op, ast.Or):
                        break
                return value
            case ast.UnaryOp():
                value = await self._value(node.operand)
                if isinstance(node.op, ast.Not):
                    return not value
                if not _numbers(value) or isinstance(node.op, ast.Invert):
                    self._refuse(node)
                return -value if isinstance(node.op, ast.USub) else +value
            case ast.Compare():
                return await self._compare(node)
            case ast.IfExp():
                return await self._value(node.body if await self._value(node.test) else node.orelse)
            case ast.Subscript():
                return await self._subscript(node)
            case ast.JoinedStr():
                return self._checked("".join([await self._text(part) for part in node.values]))
            case ast.ListComp() | ast.GeneratorExp():
                return self._checked([await self._value(node.elt) async for _ in self._each(node)])
            case ast.SetComp():
                return self._checked({await self._value(node.elt) async for _ in self._each(node)})
            case ast.DictComp():
                return self._checked(
                    {
                        await self._value(node.key): await self._value(node.value)
                        async for _ in self._each(node)
                    }
                )
            case ast.Call():
                return await self._call(node)
            case _:
                self._refuse(node)

    async def _each(self, node: Any, depth: int = 0):
        """The loops of a comprehension. Its names are gone afterwards."""
        saved = dict(self.names) if depth == 0 else {}
        loop = node.generators[depth]
        for item in self._items(await self._value(loop.iter)):
            self._step(node)
            await self._assign(loop.target, item)
            if not all([await self._value(test) for test in loop.ifs]):
                continue
            if depth + 1 == len(node.generators):
                yield
            else:
                async for _ in self._each(node, depth + 1):
                    yield
        if depth == 0:
            self.names = saved

    async def _compare(self, node: ast.Compare) -> bool:
        left = await self._value(node.left)
        for op, right_node in zip(node.ops, node.comparators, strict=True):
            right = await self._value(right_node)
            if isinstance(op, ast.Is | ast.IsNot):
                if right is not None:
                    self._refuse(node, "`is` with something other than None")
                holds = (left is None) == isinstance(op, ast.Is)
            else:
                holds = COMPARE[type(op)](left, right)
            if not holds:
                return False
            left = right
        return True

    async def _subscript(self, node: ast.Subscript) -> Any:
        holder = await self._value(node.value)
        if type(holder) not in (list, dict, str, tuple):
            self._refuse(node)
        if isinstance(node.slice, ast.Slice):
            parts = (node.slice.lower, node.slice.upper, node.slice.step)
            key: Any = slice(*[None if p is None else await self._value(p) for p in parts])
            return self._checked(holder[key])
        return holder[await self._value(node.slice)]

    async def _text(self, node: ast.expr) -> str:
        if isinstance(node, ast.Constant):
            return str(node.value)
        if not isinstance(node, ast.FormattedValue):
            self._refuse(node)
        value = await self._value(node.value)
        if node.conversion == ord("r"):
            value = repr(value)
        spec = "" if node.format_spec is None else ast.unparse(node.format_spec)[2:-1]
        if not FORMAT.fullmatch(spec):
            self._refuse(node, f"the format {spec!r}")
        return format(value, spec)

    async def _call(self, node: ast.Call) -> Any:
        if any(isinstance(a, ast.Starred) for a in node.args) or None in {
            k.arg for k in node.keywords
        }:
            self._refuse(node, "* in a call")
        if isinstance(node.func, ast.Attribute):
            holder = await self._value(node.func.value)
            name = node.func.attr
            if name not in METHODS.get(type(holder), ()):
                self._refuse(node, f"the method .{name}")
            args = [await self._value(a) for a in node.args]
            result = getattr(holder, name)(*args)
            self._checked(holder)
            if name in ("items", "keys", "values"):
                result = list(result)
            return self._checked(result)
        if not isinstance(node.func, ast.Name):
            self._refuse(node)
        name = node.func.id
        if name not in self.functions and name not in self.tools:
            known = ", ".join([*self.functions, *self.tools])
            raise SandboxError(
                f"Line {node.lineno}: there is no function {name!r} here. Available: {known}."
            )
        args = [await self._value(a) for a in node.args]
        options = {k.arg: await self._value(k.value) for k in node.keywords}
        if name in self.tools:
            self.calls += 1
            if self.calls > MAX_TOOL_CALLS:
                raise SandboxError(f"More than {MAX_TOOL_CALLS} tool calls.")
            # A copy, so that the program cannot change the data behind the tool.
            return self._checked(copy.deepcopy(await self.tools[name](*args, **options)))
        if options and (name != "sorted" or set(options) != {"reverse"}):
            self._refuse(node, f"{', '.join(options)} in {name}()")
        return self._checked(self.functions[name](*args, **options))

    # ------------------------------------------------------------ Helpers
    def _binary(self, node: Any, op: ast.operator, left: Any, right: Any) -> Any:
        # "a" * 10**9 and "%999999999d" % 1 would fill the memory, so text can only be added.
        same = type(left) is type(right) and type(left) in (str, list, tuple)
        if type(op) not in BINARY or not (
            _numbers(left, right) or (same and isinstance(op, ast.Add))
        ):
            self._refuse(node, f"{type(op).__name__} with these values")
        return self._checked(BINARY[type(op)](left, right))

    @staticmethod
    def _items(value: Any) -> list[Any]:
        """A copy, so that a loop that appends to its own list ends."""
        if type(value) not in (list, tuple, dict, set, str):
            raise TypeError(f"{type(value).__name__} is not a list")
        return list(value)

    def _step(self, node: ast.AST) -> None:
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise SandboxError("The program runs too long.")

    @staticmethod
    def _refuse(node: Any, what: str = "") -> None:
        raise SandboxError(f"Line {node.lineno}: {what or type(node).__name__} is not allowed.")
