"""Normalize a Python source snippet received from a tool call."""

import ast
from typing import TypeGuard

MAX_PYTHON_SOURCE_CHARS = 30_000


def valid_python_source(script: object) -> TypeGuard[str]:
    return (
        isinstance(script, str)
        and bool(script.strip())
        and len(script) <= MAX_PYTHON_SOURCE_CHARS
        and "\x00" not in script
    )


def strip_shell_terminator(script: str) -> str:
    body, separator, last_line = script.rstrip().rpartition("\n")
    if not separator or last_line != "EOF":
        return script
    try:
        tree = ast.parse(script)
    except SyntaxError:
        return script
    last = tree.body[-1]
    if (
        isinstance(last, ast.Expr)
        and isinstance(last.value, ast.Name)
        and last.value.id == "EOF"
        and sum(isinstance(node, ast.Name) and node.id == "EOF" for node in ast.walk(tree)) == 1
    ):
        return body + "\n"
    return script
