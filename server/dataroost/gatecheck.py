"""Static source gate used by ``dataroost check``.

The authoritative release scan lives in ``tools/scan_release.py`` (stdlib only,
runs on the target machine).  This module implements the same source rules for
the installed package so that ``dataroost check`` can verify the runtime code
without needing the repository layout.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

ALLOWED_THIRD_PARTY = frozenset({"starlette", "uvicorn"})
ALLOWED_FIRST_PARTY = frozenset({"dataroost"})
BANNED_MODULES = frozenset({"subprocess", "ctypes", "cffi", "_ctypes", "pty"})
BANNED_OS_ATTRIBUTES = frozenset(
    {
        "system",
        "popen",
        "execl",
        "execle",
        "execlp",
        "execlpe",
        "execv",
        "execve",
        "execvp",
        "execvpe",
        "spawnl",
        "spawnle",
        "spawnlp",
        "spawnlpe",
        "spawnv",
        "spawnve",
        "spawnvp",
        "spawnvpe",
        "posix_spawn",
        "posix_spawnp",
        "fork",
        "forkpty",
    }
)
BANNED_DYNAMIC_CALLS = frozenset({"__import__"})


@dataclass(frozen=True)
class GateIssue:
    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def _stdlib_names() -> frozenset[str]:
    names = set(getattr(sys, "stdlib_module_names", frozenset()))
    names.add("__future__")
    return frozenset(names)


def _top_level(module: str) -> str:
    return module.split(".", 1)[0]


def scan_python_source(path: Path, *, allowed_first_party: frozenset[str] = ALLOWED_FIRST_PARTY) -> list[GateIssue]:
    issues: list[GateIssue] = []
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        return [GateIssue(str(path), 0, f"无法解析 Python 源文件: {exc}")]

    stdlib = _stdlib_names()
    rel = str(path)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module = alias.name
                top = _top_level(module)
                if top in BANNED_MODULES:
                    issues.append(GateIssue(rel, node.lineno, f"禁止导入模块 {module}"))
                    continue
                if module == "os" or top == "os":
                    continue
                if top not in stdlib and top not in ALLOWED_THIRD_PARTY and top not in allowed_first_party:
                    issues.append(
                        GateIssue(rel, node.lineno, f"导入不在白名单内: {module}")
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue  # relative import inside the package
            module = node.module or ""
            top = _top_level(module)
            if top in BANNED_MODULES:
                issues.append(GateIssue(rel, node.lineno, f"禁止导入模块 {module}"))
                continue
            if top not in stdlib and top not in ALLOWED_THIRD_PARTY and top not in allowed_first_party:
                issues.append(GateIssue(rel, node.lineno, f"导入不在白名单内: {module}"))
            for alias in node.names:
                if f"{module}.{alias.name}" in BANNED_MODULES or alias.name in BANNED_MODULES:
                    if top not in ("", "__future__"):
                        issues.append(
                            GateIssue(rel, node.lineno, f"禁止导入模块 {module}.{alias.name}")
                        )
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "os":
                if node.attr in BANNED_OS_ATTRIBUTES:
                    issues.append(
                        GateIssue(rel, node.lineno, f"禁止调用 os.{node.attr}")
                    )
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in BANNED_DYNAMIC_CALLS:
                issues.append(
                    GateIssue(rel, node.lineno, f"禁止动态导入调用 {func.id}()")
                )
            if isinstance(func, ast.Attribute):
                if (
                    isinstance(func.value, ast.Name)
                    and func.value.id == "importlib"
                    and func.attr in ("import_module", "__import__")
                ):
                    issues.append(
                        GateIssue(rel, node.lineno, "禁止使用 importlib 动态导入")
                    )
    return issues


def scan_package(package_dir: Path) -> list[GateIssue]:
    """Scan all ``.py`` files shipped inside the Python package directory."""
    issues: list[GateIssue] = []
    root = Path(package_dir).resolve()
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        issues.extend(scan_python_source(path, allowed_first_party=ALLOWED_FIRST_PARTY | {root.name}))
    return issues
