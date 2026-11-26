"""MCP stdio server — safe Python/math/code verification.

Tools: ``verify_math_expression``, ``check_complexity_snippet``.
Uses restricted AST evaluation — never unrestricted ``eval`` / OS commands.
"""

from __future__ import annotations

import ast
import math
import operator
from typing import Any

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("study-verify")

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_ALLOWED_FUNCS = {
    "sqrt": math.sqrt,
    "log": math.log,
    "log2": math.log2,
    "log10": math.log10,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
}
_ALLOWED_NAMES = {"pi": math.pi, "e": math.e}


def _safe_eval(node: ast.AST) -> Any:
    """Recursively evaluate a restricted math AST."""
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id in _ALLOWED_NAMES:
        return _ALLOWED_NAMES[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_safe_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        return _BIN_OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id not in _ALLOWED_FUNCS:
            raise ValueError(f"Function not allowed: {node.func.id}")
        args = [_safe_eval(a) for a in node.args]
        return _ALLOWED_FUNCS[node.func.id](*args)
    raise ValueError(f"Unsupported expression node: {type(node).__name__}")


@mcp.tool()
def verify_math_expression(expression: str, expected: float | None = None) -> dict[str, Any]:
    """Safely evaluate a math expression; optionally compare to expected value."""
    try:
        tree = ast.parse(expression, mode="eval")
        value = float(_safe_eval(tree))
        out: dict[str, Any] = {"ok": True, "expression": expression, "value": value}
        if expected is not None:
            out["expected"] = expected
            out["match"] = abs(value - float(expected)) < 1e-6
        return out
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "expression": expression, "error": str(exc)}


@mcp.tool()
def check_complexity_snippet(code: str) -> dict[str, Any]:
    """Heuristic complexity check for short Python snippets (loops / recursion cues)."""
    lowered = code.lower()
    nested_fors = code.count("for ") >= 2 and "\n" in code
    hints: list[str] = []
    guess = "O(1)~O(n)"
    if "for " in code and "for " in code[code.find("for ") + 4 :]:
        guess = "Likely O(n²) if independent nested loops"
        hints.append("nested_loops")
    elif "for " in code or "while " in code:
        guess = "Likely O(n)"
        hints.append("single_loop")
    if "recursion" in lowered or ("def " in code and code.count("def ") == 1 and "(" in code):
        if any(name in code for name in ("fib", "recur", "dfs", "dp")):
            hints.append("possible_exponential_or_dp")
    if "sort(" in lowered or "sorted(" in lowered:
        guess = "Dominated by sort → ~O(n log n)"
        hints.append("sort")
    # Syntax safety: parse only, never exec
    syntax_ok = True
    syntax_error = None
    try:
        ast.parse(code)
    except SyntaxError as exc:
        syntax_ok = False
        syntax_error = str(exc)
    return {
        "ok": syntax_ok,
        "complexity_guess": guess,
        "hints": hints,
        "nested_fors_heuristic": nested_fors,
        "syntax_error": syntax_error,
    }


if __name__ == "__main__":
    mcp.run()
