"""Read a Celery task's (or background job's) source from its module.

The test setup replaces Celery with a stub, so a decorated task cannot be called or inspected
at run time; its function definition is read from the file instead.
"""
import ast
import pathlib

_BACKEND = pathlib.Path(__file__).parents[1]


def task_function(name: str, module: str = "tasks/sync_tasks.py") -> ast.FunctionDef:
    tree = ast.parse((_BACKEND / module).read_text())
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def decorators(name: str, module: str = "tasks/sync_tasks.py") -> list[str]:
    return [ast.unparse(d) for d in task_function(name, module).decorator_list]


def handler_types(name: str) -> list[str]:
    """The exception types the task's `except` clauses name, in order."""
    return [
        ast.unparse(h.type)
        for node in ast.walk(task_function(name)) if isinstance(node, ast.Try)
        for h in node.handlers if h.type is not None
    ]
