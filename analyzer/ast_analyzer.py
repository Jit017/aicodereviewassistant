"""
Static analysis of Python source using the `ast` module.

Collects structure (functions, classes), detects nested loops, long functions,
unused imports/locals, unreachable statements, and simple smells.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any


@dataclass
class FunctionInfo:
    name: str
    lineno: int
    end_lineno: int | None
    is_async: bool
    arg_count: int

    @property
    def line_count(self) -> int:
        if self.end_lineno is None:
            return 0
        return self.end_lineno - self.lineno + 1


@dataclass
class ClassInfo:
    name: str
    lineno: int
    end_lineno: int | None


@dataclass
class AnalysisResult:
    """Structured output consumed by the API layer."""

    functions: list[FunctionInfo] = field(default_factory=list)
    classes: list[ClassInfo] = field(default_factory=list)
    max_loop_nesting: int = 0
    issues: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


LONG_FUNCTION_LINES = 50
MAX_NESTING_WARN = 4


def _stmt_list_unreachable(body: list[ast.stmt], parent_label: str) -> list[dict[str, Any]]:
    """Flag statements after return/raise in the same flat block (sequential control flow)."""
    out: list[dict[str, Any]] = []
    dead = False
    for stmt in body:
        if dead:
            out.append(
                {
                    "severity": "warning",
                    "category": "unreachable_code",
                    "message": f"Unreachable code after return/raise in {parent_label}",
                    "line": getattr(stmt, "lineno", None),
                    "suggestion": "Remove dead code or restructure control flow.",
                }
            )
        if isinstance(stmt, (ast.Return, ast.Raise)):
            dead = True
        elif isinstance(stmt, ast.If):
            dead = False
        # Loops / try can contain breaks; do not mark following stmts unreachable from loop alone.
    return out


def _walk_stmt_lists_for_unreachable(node: ast.AST, label: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        issues.extend(_stmt_list_unreachable(node.body, f"function '{node.name}'"))
        for child in node.body:
            issues.extend(_walk_stmt_lists_for_unreachable(child, label))
    elif isinstance(node, ast.ClassDef):
        for child in node.body:
            issues.extend(_walk_stmt_lists_for_unreachable(child, label))
    elif isinstance(node, ast.If):
        issues.extend(_stmt_list_unreachable(node.body, label))
        issues.extend(_stmt_list_unreachable(node.orelse, label))
        for child in node.body + node.orelse:
            issues.extend(_walk_stmt_lists_for_unreachable(child, label))
    elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
        issues.extend(_stmt_list_unreachable(node.body, label))
        issues.extend(_stmt_list_unreachable(node.orelse, label))
        for child in node.body + node.orelse:
            issues.extend(_walk_stmt_lists_for_unreachable(child, label))
    elif isinstance(node, ast.Try):
        issues.extend(_stmt_list_unreachable(node.body, label))
        for h in node.handlers:
            issues.extend(_stmt_list_unreachable(h.body, label))
        issues.extend(_stmt_list_unreachable(node.orelse, label))
        issues.extend(_stmt_list_unreachable(node.finalbody, label))
        for child in node.body:
            issues.extend(_walk_stmt_lists_for_unreachable(child, label))
    return issues


class _LoopNestingVisitor(ast.NodeVisitor):
    """Tracks maximum nesting depth of loop constructs (for/while/async for)."""

    def __init__(self) -> None:
        self.max_depth = 0
        self._depth = 0

    def _enter_loop(self) -> None:
        self._depth += 1
        self.max_depth = max(self.max_depth, self._depth)

    def _exit_loop(self) -> None:
        self._depth -= 1

    def visit_For(self, node: ast.For) -> Any:
        self._enter_loop()
        self.generic_visit(node)
        self._exit_loop()

    def visit_AsyncFor(self, node: ast.AsyncFor) -> Any:
        self._enter_loop()
        self.generic_visit(node)
        self._exit_loop()

    def visit_While(self, node: ast.While) -> Any:
        self._enter_loop()
        self.generic_visit(node)
        self._exit_loop()


class _ImportRecord:
    __slots__ = ("name", "lineno", "is_from")

    def __init__(self, name: str, lineno: int, is_from: bool) -> None:
        self.name = name
        self.lineno = lineno
        self.is_from = is_from


def _collect_imports(tree: ast.Module) -> list[_ImportRecord]:
    records: list[_ImportRecord] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                records.append(_ImportRecord(bound, node.lineno, False))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                records.append(_ImportRecord(bound, node.lineno, True))
    return records


class _NameUseCollector(ast.NodeVisitor):
    """Collects simple names used in Load context (module-level usage for import checking)."""

    def __init__(self) -> None:
        self.loads: set[str] = set()

    def visit_Name(self, node: ast.Name) -> Any:
        if isinstance(node.ctx, ast.Load):
            self.loads.add(node.id)
        self.generic_visit(node)


def _all_used_names_in_module(tree: ast.Module) -> set[str]:
    """All Load names anywhere (for a simpler unused-import heuristic)."""
    col = _NameUseCollector()
    col.visit(tree)
    return col.loads


class _LocalScopeAnalyzer(ast.NodeVisitor):
    """
    For one function: assigned vs used simple names (best-effort, ignores del/nonlocal quirks).
    """

    def __init__(self) -> None:
        self.assigned: set[str] = set()
        self.used: set[str] = set()
        self.arg_names: set[str] = set()

    def _add_target_names(self, target: ast.expr) -> None:
        if isinstance(target, ast.Name) and isinstance(target.ctx, ast.Store):
            self.assigned.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._add_target_names(elt)

    def visit_arg(self, node: ast.arg) -> Any:
        self.arg_names.add(node.arg)

    def visit_Name(self, node: ast.Name) -> Any:
        if isinstance(node.ctx, ast.Load):
            self.used.add(node.id)
        elif isinstance(node.ctx, ast.Store):
            self.assigned.add(node.id)
        self.generic_visit(node)


def _analyze_function_locals(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    analyzer = _LocalScopeAnalyzer()
    for a in func.args.posonlyargs + func.args.args:
        analyzer.visit_arg(a)
    if func.args.vararg:
        analyzer.visit_arg(func.args.vararg)
    for a in func.args.kwonlyargs:
        analyzer.visit_arg(a)
    if func.args.kwarg:
        analyzer.visit_arg(func.args.kwarg)

    for stmt in func.body:
        analyzer.visit(stmt)

    # Heuristic: assigned but never read (excluding underscore convention).
    for name in sorted(analyzer.assigned):
        if name.startswith("_"):
            continue
        if name not in analyzer.used and name not in analyzer.arg_names:
            issues.append(
                {
                    "severity": "warning",
                    "category": "unused_variable",
                    "message": f"Local variable '{name}' may be unused in '{func.name}'",
                    "line": func.lineno,
                    "suggestion": "Remove the assignment or use the variable; prefix with _ if intentionally unused.",
                }
            )
    return issues


class _SmellVisitor(ast.NodeVisitor):
    """Detects bare except, star-import, long parameter lists."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> Any:
        if node.type is None:
            self.issues.append(
                {
                    "severity": "warning",
                    "category": "code_smell",
                    "message": "Bare `except:` catches all exceptions including KeyboardInterrupt",
                    "line": node.lineno,
                    "suggestion": "Catch `Exception` or a specific type and re-raise if needed.",
                }
            )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> Any:
        for alias in node.names:
            if alias.name == "*":
                self.issues.append(
                    {
                        "severity": "info",
                        "category": "code_smell",
                        "message": "`from module import *` pollutes namespace and hinders static analysis",
                        "line": node.lineno,
                        "suggestion": "Import explicit names.",
                    }
                )
        self.generic_visit(node)


def analyze_python_source(source: str) -> AnalysisResult:
    """
    Parse `source` and run static checks. Raises SyntaxError if the code is invalid Python.
    """
    tree = ast.parse(source)
    result = AnalysisResult()

    # --- Structure: functions & classes ---
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", None)
            result.functions.append(
                FunctionInfo(
                    name=node.name,
                    lineno=node.lineno,
                    end_lineno=end,
                    is_async=isinstance(node, ast.AsyncFunctionDef),
                    arg_count=len(node.args.args)
                    + len(node.args.posonlyargs)
                    + len(node.args.kwonlyargs)
                    + (1 if node.args.vararg else 0)
                    + (1 if node.args.kwarg else 0),
                )
            )
        elif isinstance(node, ast.ClassDef):
            result.classes.append(
                ClassInfo(
                    name=node.name,
                    lineno=node.lineno,
                    end_lineno=getattr(node, "end_lineno", None),
                )
            )

    # --- Loop nesting ---
    lv = _LoopNestingVisitor()
    lv.visit(tree)
    result.max_loop_nesting = lv.max_depth

    issues: list[dict[str, Any]] = []

    # --- Long functions ---
    long_count = 0
    for fn in result.functions:
        if fn.line_count > LONG_FUNCTION_LINES:
            long_count += 1
            issues.append(
                {
                    "severity": "warning",
                    "category": "long_function",
                    "message": f"Function '{fn.name}' is {fn.line_count} lines (>{LONG_FUNCTION_LINES})",
                    "line": fn.lineno,
                    "suggestion": "Split into smaller helpers or extract logical sections.",
                }
            )
        if fn.arg_count > 7:
            issues.append(
                {
                    "severity": "info",
                    "category": "code_smell",
                    "message": f"Function '{fn.name}' has {fn.arg_count} parameters (consider a config object or kwargs)",
                    "line": fn.lineno,
                    "suggestion": "Group related parameters into a dataclass or dict.",
                }
            )

    # --- Excessive nesting warning ---
    if result.max_loop_nesting >= MAX_NESTING_WARN:
        issues.append(
            {
                "severity": "warning",
                "category": "nesting",
                "message": f"Loop nesting depth {result.max_loop_nesting} is high",
                "line": None,
                "suggestion": "Refactor nested loops into functions or use comprehensions / itertools.",
            }
        )

    # --- Unreachable (sequential blocks) ---
    for node in tree.body:
        issues.extend(_walk_stmt_lists_for_unreachable(node, "module"))

    # --- Unused imports (module-level bindings vs usage in module-level + imports used in nested scopes) ---
    imports = _collect_imports(tree)
    all_used = _all_used_names_in_module(tree)
    for rec in imports:
        if rec.name not in all_used:
            issues.append(
                {
                    "severity": "warning",
                    "category": "unused_import",
                    "message": f"Import '{rec.name}' appears unused",
                    "line": rec.lineno,
                    "suggestion": "Remove the import or use it.",
                }
            )

    # --- Per-function: unused locals (unreachable in functions is covered by recursive walk above) ---
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            issues.extend(_analyze_function_locals(node))

    smell_v = _SmellVisitor()
    smell_v.visit(tree)
    issues.extend(smell_v.issues)

    result.issues = issues

    # Warnings vs. informational smells — avoid double-counting (e.g. bare except is warning + smell).
    warning_like = sum(1 for i in issues if i.get("severity") == "warning")
    smell_like = sum(
        1
        for i in issues
        if i.get("category") == "code_smell" and i.get("severity") == "info"
    )

    result.metrics = {
        "function_count": len(result.functions),
        "class_count": len(result.classes),
        "max_loop_nesting": result.max_loop_nesting,
        "long_function_count": long_count,
        "issue_count": len(issues),
        "warning_count": warning_like,
        "smell_count": smell_like,
    }
    return result
