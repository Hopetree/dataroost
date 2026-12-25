#!/usr/bin/env python3
"""DataRoost runtime environment gate (stdlib + starlette/uvicorn only).

Run on the target machine from the unpacked release directory::

    python3.12 -B tools/runtime_gate.py --root .
    python3.12 -B tools/runtime_gate.py --root . --report runtime-gate-report.txt

The gate verifies the runtime environment and the release tree:

1. Python version and release package text/import/asset scan.
2. Core stdlib capabilities: sqlite3 WAL + Connection.backup(), hashlib.scrypt,
   ssl module.
3. A minimal Starlette + Uvicorn server locked to the pure-Python stack
   (loop="asyncio", http="h11", ws="none", workers=1, reload=False) serving
   JSON GET/POST and a static file over real HTTP.
4. Runtime module tracking: every loaded non-standard-library module must come
   from a ``.py`` source file (no third-party ``.so``/``.pyd``/native extension),
   and accelerator packages (uvloop/httptools/websockets/watchfiles/ctypes/...)
   must not be loaded.

No network access, no subprocesses and no package installation are used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sqlite3
import ssl
import sys
import sysconfig
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""
    lines: list[str] = field(default_factory=list)


class Report:
    def __init__(self) -> None:
        self.results: list[CheckResult] = []

    def add(self, name: str, passed: bool, detail: str = "", lines: list[str] | None = None) -> None:
        self.results.append(CheckResult(name, bool(passed), detail, lines or []))

    @property
    def ok(self) -> bool:
        return all(result.passed for result in self.results)

    def render(self) -> str:
        out: list[str] = []
        out.append("DataRoost runtime gate report")
        out.append(f"python: {sys.version.split()[0]} ({sys.executable})")
        out.append(f"platform: {sys.platform}")
        out.append("")
        for result in self.results:
            marker = "PASS" if result.passed else "FAIL"
            suffix = f" - {result.detail}" if result.detail else ""
            out.append(f"[{marker}] {result.name}{suffix}")
            for line in result.lines:
                out.append(f"       {line}")
        out.append("")
        out.append(f"summary: {sum(1 for r in self.results if r.passed)}/{len(self.results)} checks passed")
        out.append("RESULT: " + ("PASS" if self.ok else "FAIL"))
        return "\n".join(out)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def check_python(report: Report) -> None:
    version = sys.version_info
    report.add(
        "Python 版本 >= 3.12",
        version >= (3, 12),
        f"{version.major}.{version.minor}.{version.micro}"
        + ("" if version[:2] == (3, 12) else "（提示：运行环境要求 3.12）"),
    )


def check_tree_scan(root: Path, report: Report) -> None:
    sys.path.insert(0, str(HERE))
    try:
        import scan_release  # type: ignore[import-not-found]
    except Exception as exc:  # pragma: no cover - defensive
        report.add("发布目录扫描", False, f"无法加载 scan_release.py: {exc}")
        return
    try:
        issues = scan_release.scan_release(root)
    except Exception as exc:  # pragma: no cover - defensive
        report.add("发布目录扫描", False, f"扫描异常: {exc}")
        return
    lines = [str(issue) for issue in issues[:50]]
    if len(issues) > 50:
        lines.append(f"... 另有 {len(issues) - 50} 个问题")
    report.add(
        "发布目录文本/导入/资源扫描",
        not issues,
        f"{len(issues)} 个问题" if issues else f"根目录 {root}",
        lines,
    )


def check_sqlite(report: Report) -> None:
    try:
        with tempfile.TemporaryDirectory(prefix="dataroost-gate-") as tmp:
            src_path = Path(tmp) / "source.db"
            backup_path = Path(tmp) / "backup.db"
            src = sqlite3.connect(src_path)
            mode_row = src.execute("PRAGMA journal_mode = WAL").fetchone()
            mode = str(mode_row[0]).lower() if mode_row else "unknown"
            src.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
            src.execute("INSERT INTO t (value) VALUES ('中文-value')")
            src.commit()
            dst = sqlite3.connect(backup_path)
            src.backup(dst)
            value = dst.execute("SELECT value FROM t WHERE id = 1").fetchone()[0]
            dst.close()
            src.close()
            integrity = sqlite3.connect(backup_path).execute("PRAGMA integrity_check").fetchone()[0]
            passed = mode == "wal" and value == "中文-value" and integrity == "ok"
            report.add(
                "sqlite3 WAL + Connection.backup()",
                passed,
                f"journal_mode={mode}, backup_value_ok={value == '中文-value'}, integrity={integrity}",
            )
    except Exception as exc:
        report.add("sqlite3 WAL + Connection.backup()", False, f"异常: {exc}")


def check_scrypt(report: Report) -> None:
    try:
        digest = hashlib.scrypt(
            b"dataroost-gate-password",
            salt=b"0123456789abcdef",
            n=2**14,
            r=8,
            p=1,
            dklen=32,
            maxmem=64 * 1024 * 1024,
        )
        again = hashlib.scrypt(
            b"dataroost-gate-password",
            salt=b"0123456789abcdef",
            n=2**14,
            r=8,
            p=1,
            dklen=32,
            maxmem=64 * 1024 * 1024,
        )
        passed = len(digest) == 32 and digest == again
        report.add("hashlib.scrypt", passed, digest.hex()[:16] + "...")
    except Exception as exc:
        report.add("hashlib.scrypt", False, f"异常: {exc}")


def check_ssl(report: Report) -> None:
    try:
        context = ssl.create_default_context()
        report.add(
            "ssl 模块可用",
            isinstance(context, ssl.SSLContext),
            f"OpenSSL {ssl.OPENSSL_VERSION}",
        )
    except Exception as exc:
        report.add("ssl 模块可用", False, f"异常: {exc}")


def _http_request(url: str, *, data: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, response.read()


def check_minimal_server(report: Report) -> None:
    """Start the locked minimal Starlette + Uvicorn app and probe it over HTTP."""
    try:
        import uvicorn
        from starlette.applications import Starlette
        from starlette.requests import Request
        from starlette.responses import FileResponse, JSONResponse
        from starlette.routing import Route
    except Exception as exc:
        report.add(
            "Starlette + Uvicorn 最小服务",
            False,
            f"无法导入 starlette/uvicorn: {exc}",
        )
        return

    with tempfile.TemporaryDirectory(prefix="dataroost-gate-static-") as tmp:
        static_file = Path(tmp) / "hello.txt"
        static_file.write_text("static-ok-中文", encoding="utf-8")

        async def health(_: Request) -> JSONResponse:
            return JSONResponse({"status": "ok", "unicode": "中文", "value": 42})

        async def echo(request: Request) -> JSONResponse:
            body = await request.json()
            return JSONResponse({"received": body})

        async def static(_: Request) -> FileResponse:
            return FileResponse(static_file, media_type="text/plain; charset=utf-8")

        app = Starlette(
            routes=[
                Route("/health", health, methods=["GET"]),
                Route("/echo", echo, methods=["POST"]),
                Route("/static", static, methods=["GET"]),
            ]
        )

        port = _find_free_port()
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            loop="asyncio",
            http="h11",
            ws="none",
            workers=1,
            reload=False,
            lifespan="off",
            log_config=None,
            access_log=False,
            server_header=False,
        )
        server = uvicorn.Server(config)
        # Signal handlers can only be installed in the main thread.
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        thread = threading.Thread(target=server.run, name="runtime-gate-server", daemon=True)
        thread.start()

        detail = ""
        passed = False
        lines: list[str] = []
        try:
            base = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                if not thread.is_alive():
                    break
                try:
                    status, body = _http_request(f"{base}/health")
                    if status == 200:
                        break
                except Exception:
                    time.sleep(0.05)

            status, body = _http_request(f"{base}/health")
            payload = json.loads(body.decode("utf-8"))
            status_echo, body_echo = _http_request(
                f"{base}/echo",
                data=json.dumps({"hello": "世界"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            echo_payload = json.loads(body_echo.decode("utf-8"))
            status_static, body_static = _http_request(f"{base}/static")
            static_text = body_static.decode("utf-8")
            passed = (
                status == 200
                and payload == {"status": "ok", "unicode": "中文", "value": 42}
                and status_echo == 200
                and echo_payload == {"received": {"hello": "世界"}}
                and status_static == 200
                and static_text == "static-ok-中文"
            )
            detail = f"loop=asyncio http=h11 ws=none workers=1 reload=False port={port}"
            lines.append(f"GET /health -> {status} {payload}")
            lines.append(f"POST /echo -> {status_echo} {echo_payload}")
            lines.append(f"GET /static -> {status_static} {static_text!r}")
        except Exception as exc:
            detail = f"最小服务探测失败: {exc}"
        finally:
            server.should_exit = True
            thread.join(timeout=8.0)

        report.add("Starlette + Uvicorn 最小服务（纯 Python 锁定配置）", passed, detail, lines)


def _under(path: Path, roots: tuple[Path, ...]) -> bool:
    for root in roots:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _is_stdlib_module(
    module_name: str,
    file_path: str | None,
    stdlib_roots: tuple[Path, ...],
    site_roots: tuple[Path, ...],
) -> bool:
    top = module_name.split(".", 1)[0]
    if file_path is None:
        return True  # built-in / frozen modules are part of the interpreter
    try:
        resolved = Path(file_path).resolve()
    except OSError:
        return False
    # In virtualenvs platstdlib can be the venv lib directory that also
    # contains site-packages, so explicitly exclude installed package roots.
    if _under(resolved, site_roots):
        return False
    if top in getattr(sys, "stdlib_module_names", frozenset()):
        return True
    return _under(resolved, stdlib_roots)


def check_loaded_modules(root: Path, report: Report) -> None:
    """Inspect sys.modules after the minimal server ran."""
    stdlib_roots: list[Path] = []
    for key in ("stdlib", "platstdlib"):
        value = sysconfig.get_path(key)
        if value:
            stdlib_roots.append(Path(value).resolve())
    site_roots: list[Path] = []
    for key in ("purelib", "platlib"):
        value = sysconfig.get_path(key)
        if value:
            site_roots.append(Path(value).resolve())
    roots = tuple(dict.fromkeys(stdlib_roots))
    sites = tuple(dict.fromkeys(site_roots))
    non_stdlib: list[tuple[str, str]] = []
    bad_modules: list[str] = []
    for name, module in sorted(sys.modules.items()):
        if module is None:
            continue
        file_path = getattr(module, "__file__", None)
        file_str = os.fspath(file_path) if file_path is not None else None
        if _is_stdlib_module(name, file_str, roots, sites):
            continue
        if file_str is None:
            bad_modules.append(f"{name}: 非标准库模块没有源文件")
            continue
        if not file_str.endswith(".py"):
            bad_modules.append(f"{name}: 非标准库模块不是 .py 源文件 ({file_str})")
            continue
        non_stdlib.append((name, file_str))

    # Our own code is covered by the AST import gate; at runtime we must not
    # have loaded third-party accelerator / native-extension packages.
    banned_loaded = sorted(
        module
        for module in (
            "_cffi_backend",
            "cffi",
            "uvloop",
            "httptools",
            "websockets",
            "wsproto",
            "watchfiles",
            "cryptography",
            "bcrypt",
            "pydantic_core",
            "yaml",
            "aiohttp",
            "nacl",
        )
        if module in sys.modules
    )
    if banned_loaded:
        bad_modules.append("运行时加载了禁止的第三方二进制/加速模块: " + ", ".join(banned_loaded))

    top_levels = sorted({name.split(".", 1)[0] for name, _ in non_stdlib})
    lines = [f"loaded non-stdlib modules: {len(non_stdlib)} (top-level: {', '.join(top_levels)})"]
    for name, file_str in non_stdlib[:100]:
        lines.append(f"{name} -> {file_str}")
    if len(non_stdlib) > 100:
        lines.append(f"... 另有 {len(non_stdlib) - 100} 个模块")
    lines.extend(bad_modules)
    report.add(
        "运行期模块追踪（非标准库模块必须来自 .py 源文件）",
        not bad_modules,
        "" if not bad_modules else f"{len(bad_modules)} 个问题",
        lines,
    )


def run_gate(root: Path) -> Report:
    report = Report()
    check_python(report)
    check_tree_scan(root, report)
    check_sqlite(report)
    check_scrypt(report)
    check_ssl(report)
    check_minimal_server(report)
    check_loaded_modules(root, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DataRoost 运行环境二进制与纯文本门禁")
    parser.add_argument("--root", default=".", help="发布目录根路径（默认当前目录）")
    parser.add_argument("--report", default=None, help="将门禁报告写入指定文本文件")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    report = run_gate(root)
    rendered = report.render()
    print(rendered)
    if args.report:
        target = Path(args.report)
        try:
            target.write_text(rendered + "\n", encoding="utf-8")
            print(f"\n报告已写入: {target}")
        except OSError as exc:
            print(f"\n无法写入报告文件 {target}: {exc}", file=sys.stderr)
            return 1
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
