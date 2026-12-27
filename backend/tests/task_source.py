"""Read a Celery task's source from sync_tasks.py.

The test setup replaces Celery with a stub, so a decorated task cannot be called or inspected
at run time; its function definition is read from the file instead.
"""
import ast
import pathlib

_SOURCE = pathlib.Path(__file__).parents[1] / "tasks" / "sync_tasks.py"


def task_function(name: str) -> ast.FunctionDef:
    tree = ast.parse(_SOURCE.read_text())
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def decorators(name: str) -> list[str]:
    return [ast.unparse(d) for d in task_function(name).decorator_list]


def handler_types(name: str) -> list[str]:
    """The exception types the task's `except` clauses name, in order."""
    return [
        ast.unparse(h.type)
        for node in ast.walk(task_function(name)) if isinstance(node, ast.Try)
        for h in node.handlers if h.type is not None
    ]
