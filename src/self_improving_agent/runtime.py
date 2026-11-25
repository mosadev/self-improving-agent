"""Safe, bounded tools and execution traces.

No subprocess, filesystem or network tools are exposed to generated agents.
"""
from __future__ import annotations
import ast
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from time import monotonic
from typing import Any

class ToolError(ValueError):
    pass

@dataclass(frozen=True)
class Step:
    kind: str
    content: str
    elapsed_ms: int

_ALLOWED_BIN = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
_ALLOWED_UNARY = (ast.UAdd, ast.USub)

def calculator(expression: str, *, previous: str | None = None) -> str:
    """Evaluate decimal arithmetic from an AST, never Python eval()."""
    if not isinstance(expression, str) or len(expression) > 180:
        raise ToolError("Expression must be at most 180 characters")
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError):
        raise ToolError("Invalid arithmetic expression") from None
    count = 0
    def walk(node: ast.AST, depth: int = 0) -> Decimal:
        nonlocal count
        count += 1
        if depth > 12 or count > 64:
            raise ToolError("Expression too complex")
        if isinstance(node, ast.Expression):
            return walk(node.body, depth + 1)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = Decimal(str(node.value))
        elif isinstance(node, ast.Name) and node.id == "previous" and previous is not None:
            value = Decimal(previous)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, _ALLOWED_UNARY):
            child = walk(node.operand, depth + 1)
            value = child if isinstance(node.op, ast.UAdd) else -child
        elif isinstance(node, ast.BinOp) and isinstance(node.op, _ALLOWED_BIN):
            left, right = walk(node.left, depth + 1), walk(node.right, depth + 1)
            try:
                if isinstance(node.op, ast.Add): value = left + right
                elif isinstance(node.op, ast.Sub): value = left - right
                elif isinstance(node.op, ast.Mult): value = left * right
                elif isinstance(node.op, ast.Div): value = left / right
                else:
                    if right != int(right) or abs(right) > 12:
                        raise ToolError("Exponent must be an integer from -12 to 12")
                    value = left ** int(right)
            except (InvalidOperation, ZeroDivisionError, OverflowError):
                raise ToolError("Arithmetic domain error") from None
        else:
            raise ToolError("Only numbers and +, -, *, /, ** are allowed")
        if not value.is_finite() or abs(value) > Decimal("1e30"):
            raise ToolError("Result outside numeric bounds")
        return value
    return str(walk(tree).normalize())

def run_tools(spec: Any, task: dict, *, deadline: float | None = None) -> tuple[list[Step], str | None]:
    """A task can provide an explicit calculator_expression, never arbitrary code."""
    steps: list[Step] = []
    if "calculations" in task:
        expressions = task["calculations"]
        if "calculator" not in spec.tools:
            raise ToolError("Calculator is not permitted")
        if not isinstance(expressions, list) or not expressions or len(expressions) > spec.max_steps:
            raise ToolError("Invalid multi-step calculation or step budget exceeded")
        current = None
        for expression in expressions:
            start = monotonic()
            if deadline is not None and start > deadline:
                raise ToolError("Time budget exceeded")
            current = calculator(expression, previous=current)
            steps.append(Step("calculator", current, int((monotonic() - start) * 1000)))
        return steps, current
    expr = task.get("calculator_expression")
    if expr is None and "source_query" in task:
        if "source_search" not in spec.tools:
            raise ToolError("Source search is not permitted")
        from .evidence import source_search
        results = source_search(task["source_query"], task.get("sources", []))
        steps.append(Step("source_search", __import__("json").dumps(results), 0))
        return steps, __import__("json").dumps(results)
    if expr is None and "code" in task:
        if "code_review" not in spec.tools:
            raise ToolError("Code review is not permitted")
        from .evidence import static_code_review
        result = static_code_review(task["code"])
        steps.append(Step("code_review", __import__("json").dumps(result), 0))
        return steps, __import__("json").dumps(result)
    if expr is None:
        return steps, None
    if "calculator" not in spec.tools:
        raise ToolError("Calculator is not permitted by this agent specification")
    if spec.max_steps < 1:
        raise ToolError("Step budget exhausted")
    start = monotonic()
    if deadline is not None and start > deadline:
        raise ToolError("Time budget exceeded")
    result = calculator(expr)
    if deadline is not None and monotonic() > deadline:
        raise ToolError("Time budget exceeded")
    steps.append(Step("calculator", result, int((monotonic() - start) * 1000)))
    return steps, result

def trace_dict(steps: list[Step]) -> list[dict]:
    return [asdict(step) for step in steps]
