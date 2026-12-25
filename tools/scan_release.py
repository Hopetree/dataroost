#!/usr/bin/env python3
"""Release package scanner for DataRoost (stdlib only, zero-install Python 3.12 compatible).

Checks a release directory against the runtime binary gate:

* only whitelisted plain-text file extensions are allowed
* no binary magic bytes, no NUL bytes, no invalid UTF-8
* no executable permission bits, symlinks, hidden files or dependency dirs
* every Python file only imports the stdlib + starlette + uvicorn (or local
  project modules) and never imports/calls process spawning or native loading
  facilities (subprocess, ctypes, cffi, os.system, os.exec*, os.spawn*, ...)
* frontend assets contain no WASM, no @font-face / font files, no CDN or
  remote resource references and no source map references

Usage::

    python3.12 -B tools/scan_release.py --root .

Exit code 0 means the tree passed; 1 means at least one issue was found.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTENSIONS = frozenset(
    {
        ".py",
        ".html",
        ".css",
        ".js",
        ".mjs",
        ".cjs",
        ".json",
        ".svg",
        ".toml",
        ".md",
        ".txt",
        ".sql",
        ".service",
    }
)
FORBIDDEN_DIR_NAMES = frozenset(
    {"node_modules", "__pycache__", ".git", ".hg", ".svn", ".venv", "venv", ".pytest_cache"}
)
ALLOWED_THIRD_PARTY = frozenset({"starlette", "uvicorn"})
BANNED_MODULES = frozenset(
    {"subprocess", "ctypes", "cffi", "_ctypes", "pty", "multiprocessing"}
)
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
        "startfile",
    }
)
BANNED_CALL_NAMES = frozenset(
    {"__import__", "create_subprocess_exec", "create_subprocess_shell"}
)
BINARY_EXTENSIONS = frozenset(
    {
        ".so",
        ".pyd",
        ".dll",
        ".dylib",
        ".node",
        ".wasm",
        ".exe",
        ".bin",
        ".o",
        ".a",
        ".pyc",
        ".pyo",
        ".class",
        ".jar",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".pdf",
        ".zip",
        ".gz",
        ".tar",
        ".db",
    }
)
BINARY_MAGIC = (
    (b"\x7fELF", "ELF 可执行文件"),
    (b"MZ", "PE/Windows 可执行文件"),
    (b"\xcf\xfa\xed\xfe", "Mach-O 二进制"),
    (b"\xce\xfa\xed\xfe", "Mach-O 二进制"),
    (b"\xfe\xed\xfa\xce", "Mach-O 二进制"),
    (b"\xfe\xed\xfa\xcf", "Mach-O 二进制"),
    (b"\xca\xfe\xba\xbe", "Mach-O/Java 二进制"),
    (b"\x00asm", "WASM 模块"),
    (b"\x89PNG\r\n\x1a\n", "PNG 图片"),
    (b"\xff\xd8\xff", "JPEG 图片"),
    (b"PK\x03\x04", "ZIP 归档"),
    (b"\x1f\x8b", "gzip 归档"),
    (b"%PDF-", "PDF 文档"),
    (b"wOFF", "WOFF 字体"),
    (b"wOF2", "WOFF2 字体"),
)

FRONTEND_TEXT_EXTENSIONS = frozenset({".html", ".css", ".js", ".mjs", ".cjs"})
FORBIDDEN_ASSET_HOSTS = (
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "cdn.jsdelivr.net",
    "unpkg.com",
    "cdnjs.cloudflare.com",
    "cdn.bootcdn.net",
    "use.fontawesome.com",
    "code.jquery.com",
    "stackpath.bootstrapcdn.com",
)

_ASSET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"<script[^>]+src\s*=\s*[\"']\s*(?:https?:)?//", re.I), "HTML 引用外部脚本"),
    (re.compile(r"<link[^>]+href\s*=\s*[\"']\s*(?:https?:)?//", re.I), "HTML 引用外部资源"),
    (re.compile(r"@import\s+(?:url\()?\s*[\"']?\s*(?:https?:)?//", re.I), "CSS 引用外部样式"),
    (re.compile(r"url\(\s*[\"']?\s*(?:https?:)?//", re.I), "CSS/JS 引用外部 URL 资源"),
    (re.compile(r"@font-face", re.I), "禁止 @font-face 外部/内嵌字体"),
    (re.compile(r"data:(?:font|application/font|application/x-font)", re.I), "禁止内嵌字体数据"),
    (re.compile(r"\.(?:woff2?|ttf|otf|eot)\b", re.I), "引用字体文件"),
    (re.compile(r"WebAssembly", re.I), "禁止 WASM / WebAssembly"),
    (re.compile(r"sourceMappingURL\s*=", re.I), "禁止 source map 引用"),
    (re.compile(r"\bimport\s*\(\s*[\"']https?://", re.I), "JS 动态导入远程模块"),
    (re.compile(r"\bfrom\s+[\"']https?://", re.I), "JS 导入远程模块"),
    (re.compile(r"\bimportScripts\s*\(\s*[\"']https?://", re.I), "importScripts 加载远程脚本"),
)


@dataclass(frozen=True)
class Issue:
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


def _stdlib_names() -> frozenset[str]:
    names = set(getattr(sys, "stdlib_module_names", frozenset()))
    names.add("__future__")
    return frozenset(names)


def _is_local_module(top: str, py_path: Path) -> bool:
    """Allow imports of sibling tool modules or the bundled dataroost package."""
    if top == "dataroost":
        return True
    sibling = py_path.parent / f"{top}.py"
    if sibling.is_file():
        return True
    sibling_pkg = py_path.parent / top / "__init__.py"
    return sibling_pkg.is_file()


def scan_python_file(path: Path, rel: str) -> list[Issue]:
    issues: list[Issue] = []
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        return [Issue(rel, f"无法解析 Python 源文件: {exc}")]

    stdlib = _stdlib_names()
    os_aliases: set[str] = set()
    importlib_aliases: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module = alias.name
                top = module.split(".", 1)[0]
                if top in BANNED_MODULES:
                    issues.append(Issue(rel, f"第 {node.lineno} 行: 禁止导入模块 {module}"))
                    continue
                if module == "os":
                    os_aliases.add(alias.asname or "os")
                    continue
                if top == "importlib":
                    importlib_aliases.add(alias.asname or "importlib")
                    continue
                if (
                    top not in stdlib
                    and top not in ALLOWED_THIRD_PARTY
                    and not _is_local_module(top, path)
                ):
                    issues.append(
                        Issue(rel, f"第 {node.lineno} 行: 导入不在白名单内 ({module})")
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue
            module = node.module or ""
            top = module.split(".", 1)[0]
            if top in BANNED_MODULES:
                issues.append(Issue(rel, f"第 {node.lineno} 行: 禁止导入模块 {module}"))
                continue
            if module == "os":
                os_aliases.add("os")
                for alias in node.names:
                    if alias.name == "*" or alias.name in BANNED_OS_ATTRIBUTES:
                        issues.append(
                            Issue(rel, f"第 {node.lineno} 行: 禁止导入 os.{alias.name}")
                        )
                continue
            if top == "importlib":
                importlib_aliases.add("importlib")
            if (
                top not in stdlib
                and top not in ALLOWED_THIRD_PARTY
                and not _is_local_module(top, path)
            ):
                issues.append(Issue(rel, f"第 {node.lineno} 行: 导入不在白名单内 ({module})"))
            for alias in node.names:
                if alias.name in BANNED_MODULES:
                    issues.append(
                        Issue(rel, f"第 {node.lineno} 行: 禁止导入模块 {module}.{alias.name}")
                    )
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in os_aliases:
                if node.attr in BANNED_OS_ATTRIBUTES:
                    issues.append(
                        Issue(rel, f"第 {node.lineno} 行: 禁止调用 os.{node.attr}")
                    )
            if isinstance(node.value, ast.Name) and node.value.id in importlib_aliases:
                if node.attr in ("import_module", "__import__"):
                    issues.append(
                        Issue(rel, f"第 {node.lineno} 行: 禁止使用 importlib 动态导入")
                    )
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in BANNED_CALL_NAMES:
                issues.append(Issue(rel, f"第 {node.lineno} 行: 禁止调用 {func.id}()"))
            elif isinstance(func, ast.Attribute) and func.attr in BANNED_CALL_NAMES:
                issues.append(Issue(rel, f"第 {node.lineno} 行: 禁止调用 .{func.attr}()"))
    return issues


def scan_asset_file(rel: str, text: str) -> list[Issue]:
    issues: list[Issue] = []
    lower = text.lower()
    for host in FORBIDDEN_ASSET_HOSTS:
        if host in lower:
            issues.append(Issue(rel, f"引用了禁止的外部资源域名: {host}"))
    for pattern, message in _ASSET_PATTERNS:
        match = pattern.search(text)
        if match:
            line = text.count("\n", 0, match.start()) + 1
            issues.append(Issue(rel, f"第 {line} 行: {message}"))
    return issues


def scan_release(root: Path) -> list[Issue]:
    """Scan a release directory and return every gate violation found."""
    root = Path(root).resolve()
    issues: list[Issue] = []
    if not root.is_dir():
        return [Issue(str(root), "发布目录不存在或不是目录")]

    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        name = path.name

        if path.is_symlink():
            issues.append(Issue(rel, "不允许符号链接"))
            continue

        if path.is_dir():
            if name in FORBIDDEN_DIR_NAMES:
                issues.append(Issue(rel, "发布包中不允许出现该目录"))
            elif name.startswith("."):
                issues.append(Issue(rel, "不允许隐藏目录"))
            continue

        if not path.is_file():
            issues.append(Issue(rel, "不支持的目录项类型"))
            continue

        if name.startswith("."):
            issues.append(Issue(rel, "不允许隐藏文件"))
        suffix = path.suffix.lower()
        if suffix in BINARY_EXTENSIONS:
            issues.append(Issue(rel, f"禁止的文件类型: {suffix}"))
            continue
        if suffix not in ALLOWED_EXTENSIONS:
            issues.append(
                Issue(rel, f"扩展名不在文本白名单内: {suffix or '(无扩展名)'}")
            )
            continue

        try:
            mode = path.stat().st_mode
        except OSError as exc:
            issues.append(Issue(rel, f"无法读取文件状态: {exc}"))
            continue
        if mode & 0o111:
            issues.append(Issue(rel, "文件带有可执行权限位"))

        try:
            raw = path.read_bytes()
        except OSError as exc:
            issues.append(Issue(rel, f"无法读取文件: {exc}"))
            continue
        if len(raw) == 0:
            continue
        head = raw[:16]
        matched_magic = False
        for magic, label in BINARY_MAGIC:
            if head.startswith(magic):
                if magic == b"MZ" and suffix not in (".bin", ".exe"):
                    # "MZ" could theoretically be text; only flag if PE header follows.
                    if len(raw) < 0x40 or raw[0x3C:0x40] != b"\x00\x00\x00\x00":
                        # A real PE file has e_lfanew within file bounds; check bounds.
                        if len(raw) < 0x40:
                            continue
                        offset = int.from_bytes(raw[0x3C:0x40], "little")
                        if offset + 4 > len(raw) or raw[offset : offset + 4] != b"PE\x00\x00":
                            continue
                issues.append(Issue(rel, f"包含二进制内容（{label}）"))
                matched_magic = True
                break
        if matched_magic:
            continue
        if b"\x00" in raw:
            issues.append(Issue(rel, "文本文件中包含 NUL 字节"))
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            issues.append(Issue(rel, f"文件不是合法 UTF-8 文本: {exc}"))
            continue

        if suffix == ".py":
            issues.extend(scan_python_file(path, rel))
        elif suffix in FRONTEND_TEXT_EXTENSIONS:
            issues.extend(scan_asset_file(rel, text))
        elif suffix in (".svg", ".json", ".toml", ".sql", ".md", ".txt"):
            if suffix == ".svg":
                lower = text.lower()
                for host in FORBIDDEN_ASSET_HOSTS:
                    if host in lower:
                        issues.append(Issue(rel, f"SVG 引用了禁止的外部资源域名: {host}"))
                if re.search(r"<script\b", text, re.I):
                    issues.append(Issue(rel, "SVG 中不允许内嵌脚本"))
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描 DataRoost 发布目录是否满足纯文本与导入门禁")
    parser.add_argument("--root", default=".", help="待扫描的发布根目录（默认当前目录）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出问题列表")
    args = parser.parse_args(argv)

    root = Path(args.root)
    issues = scan_release(root)
    if args.json:
        import json

        print(
            json.dumps(
                {
                    "root": str(root.resolve()),
                    "ok": not issues,
                    "issues": [{"path": issue.path, "message": issue.message} for issue in issues],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"扫描目录: {root.resolve()}")
        if issues:
            print(f"发现 {len(issues)} 个问题:")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print("发布目录扫描通过：仅包含白名单文本文件，无二进制/外部资源/禁用导入。")
    return 0 if not issues else 1


if __name__ == "__main__":
    sys.exit(main())
