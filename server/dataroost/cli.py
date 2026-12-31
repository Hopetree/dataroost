"""Command line interface: ``python3.12 -B -m dataroost <command>``."""

from __future__ import annotations

import argparse
import getpass
import logging
import sys
import tempfile
import threading
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from . import __version__
from .app import create_app, create_apps_app
from .config import AppConfig, ConfigError, load_config, validate_server_ports, with_overrides
from .domain.admin import (
    is_admin_initialized,
    set_admin_password,
    validate_new_password,
)
from .domain.timeutil import format_iso, utc_now
from .domain.tokens import create_client
from .gatecheck import scan_package
from .http.static import ADMIN_DIR, SDK_DIR, SDK_FILES
from .logging_setup import configure_logging
from .maintenance import create_backup_and_record
from .storage.backups import BackupError, restore_database, validate_backup_file
from .storage.db import (
    Database,
    DatabaseError,
    SchemaError,
    compact_database,
    ensure_data_dirs,
    init_database,
    inspect_database,
    latest_schema_version,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NOT_READY = 2


def _add_data_options(parser: argparse.ArgumentParser, *, suppress: bool) -> None:
    if suppress:
        parser.add_argument("--config", dest="config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        parser.add_argument(
            "--data-dir", dest="data_dir", default=argparse.SUPPRESS, help=argparse.SUPPRESS
        )
    else:
        parser.add_argument("--config", metavar="PATH", default=None, help="配置文件路径（默认 ~/.config/dataroost/config.toml）")
        parser.add_argument("--data-dir", metavar="PATH", default=None, help="数据目录覆盖（默认 ~/.local/share/dataroost）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dataroost",
        description="DataRoost：本地 JSON 数据同步中枢与管理台（纯 Python，零安装运行）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    _add_data_options(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", metavar="<command>", required=True)

    p_init = sub.add_parser("init", help="初始化数据目录、数据库和管理员密码")
    p_init.add_argument(
        "--password-stdin",
        action="store_true",
        help="从标准输入读取一行作为管理员密码（自动化场景使用）",
    )
    p_init.add_argument(
        "--reset-password",
        action="store_true",
        help="管理员已存在时重置密码（会使现有管理会话失效）",
    )
    _add_data_options(p_init, suppress=True)

    p_serve = sub.add_parser("serve", help="启动 HTTP 服务（纯 Python asyncio + h11）")
    p_serve.add_argument("--host", default=None, help="监听地址覆盖（默认取配置 server.host）")
    p_serve.add_argument("--port", type=int, default=None, help="监听端口覆盖（默认取配置 server.port）")
    _add_data_options(p_serve, suppress=True)

    p_backup = sub.add_parser("backup", help="立即创建一份一致性备份")
    _add_data_options(p_backup, suppress=True)

    p_restore = sub.add_parser("restore", help="从备份文件恢复数据库（需先停止服务）")
    p_restore.add_argument("backup", metavar="BACKUP_DB", help="备份文件路径")
    p_restore.add_argument("--yes", action="store_true", help="跳过交互确认")
    _add_data_options(p_restore, suppress=True)

    p_vacuum = sub.add_parser(
        "vacuum", help="压缩数据库文件（VACUUM），回收已删除数据占用的空闲页；需先停止服务"
    )
    _add_data_options(p_vacuum, suppress=True)

    p_check = sub.add_parser("check", help="检查配置、数据目录、数据库、管理员与源码导入白名单")
    _add_data_options(p_check, suppress=True)

    p_version = sub.add_parser("version", help="打印版本号")
    _add_data_options(p_version, suppress=True)

    p_token = sub.add_parser("create-token", help="用命令行创建一个客户端 Token（便于脚本与调试）")
    p_token.add_argument("--name", required=True, help="客户端展示名")
    p_token.add_argument(
        "--kind", default="other", choices=["extension", "app", "other"], help="客户端类型"
    )
    p_token.add_argument(
        "--collection",
        action="append",
        default=None,
        help="允许访问的集合名，可重复指定；不指定表示允许所有集合",
    )
    p_token.add_argument(
        "--expires-in-days",
        type=int,
        default=None,
        help="Token 有效期天数（正整数）；不指定表示永不过期",
    )
    _add_data_options(p_token, suppress=True)
    return parser


def _resolve_config(args: argparse.Namespace) -> AppConfig:
    config = load_config(getattr(args, "config", None))
    return with_overrides(config, data_dir=getattr(args, "data_dir", None))


def _fatal(message: str, code: int = EXIT_ERROR) -> int:
    print(f"错误: {message}", file=sys.stderr)
    return code


def _cmd_init(args: argparse.Namespace) -> int:
    config = _resolve_config(args)
    paths = config.paths
    ensure_data_dirs(paths.data_dir, paths.backups_dir, paths.apps_dir, paths.logs_dir)
    result = init_database(paths.database_path, paths.backups_dir)
    db = Database(paths.database_path)
    already = is_admin_initialized(db)
    if already and not args.reset_password:
        print("管理员已初始化，未做修改。")
        print("如需重置管理员密码，请运行: python3.12 -B -m dataroost init --reset-password")
        return EXIT_OK

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
        if not password:
            return _fatal("标准输入未提供密码")
    else:
        password = getpass.getpass("请输入管理员密码（至少 8 个字符）: ")
        confirm = getpass.getpass("请再次输入管理员密码: ")
        if password != confirm:
            return _fatal("两次输入的密码不一致")
    try:
        validate_new_password(password)
    except ValueError as exc:
        return _fatal(str(exc))
    set_admin_password(db, password)
    print("DataRoost 初始化完成。")
    print(f"  数据目录: {paths.data_dir}")
    print(f"  数据库:   {paths.database_path} (schema v{result['schema_version']})")
    if result["applied"]:
        print(f"  已应用迁移: {result['applied']} 个")
    print("下一步:")
    print("  python3.12 -B tools/runtime_gate.py --root .    # 发布目录门禁（可选）")
    print("  python3.12 -B -m dataroost check")
    print("  python3.12 -B -m dataroost serve")
    return EXIT_OK


class _AppsServerStartError(RuntimeError):
    """Raised when the isolated hosted-apps listener cannot start."""


def _start_apps_server(
    config: AppConfig, logger: logging.Logger
) -> tuple[object, threading.Thread]:
    """Start the hosted-apps origin on a background event-loop thread."""
    import uvicorn

    apps_app = create_apps_app(config, logger=logger)
    kwargs: dict[str, object] = {
        "app": apps_app,
        "host": config.server.host,
        "port": config.server.effective_apps_port,
        "loop": "asyncio",
        "http": "h11",
        "ws": "none",
        "workers": 1,
        "reload": False,
        "log_config": None,
        "access_log": False,
        "server_header": False,
    }
    if config.server.tls_enabled:
        kwargs["ssl_certfile"] = str(Path(config.server.tls_certfile or "").expanduser())
        kwargs["ssl_keyfile"] = str(Path(config.server.tls_keyfile or "").expanduser())
    server = uvicorn.Server(uvicorn.Config(**kwargs))
    thread = threading.Thread(target=server.run, name="dataroost-apps-server", daemon=True)
    thread.start()
    deadline = time.monotonic() + 10.0
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=2.0)
        raise _AppsServerStartError(
            f"托管应用端口 {config.server.effective_apps_port} 启动失败，请检查端口是否被占用"
        )
    return server, thread


def _stop_apps_server(handle: tuple[object, threading.Thread] | None) -> None:
    if handle is None:
        return
    server, thread = handle
    server.should_exit = True  # type: ignore[attr-defined]
    thread.join(timeout=5.0)


def _warn_if_ai_tls_insecure(db: Database, config: AppConfig, logger: logging.Logger) -> None:
    if config.ai.ssl_verify_enabled:
        return
    try:
        with db.read() as conn:
            row = conn.execute("SELECT base_url FROM ai_settings WHERE id = 1").fetchone()
    except Exception:  # pragma: no cover - diagnostic warning must not block startup
        return
    if row is not None and str(row["base_url"]).lower().startswith("https://"):
        logger.warning(
            "AI 上游 HTTPS 证书校验未开启（ai.tls_verify=false 且未配置 ai.ca_file），"
            "存在中间人风险；如模型接口使用 HTTPS，请启用 ai.tls_verify 或配置 ai.ca_file"
        )


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    config = _resolve_config(args)
    if args.host is not None or args.port is not None:
        host = args.host if args.host is not None else config.server.host
        port = args.port if args.port is not None else config.server.port
        if not 1 <= port <= 65535:
            return _fatal("端口必须在 1-65535 之间")
        config = replace(config, server=replace(config.server, host=host, port=port))
    validate_server_ports(config.server)

    paths = config.paths
    if not paths.database_path.exists():
        return _fatal(
            f"数据库尚未初始化: {paths.database_path}\n请先运行: python3.12 -B -m dataroost init",
            EXIT_NOT_READY,
        )
    ensure_data_dirs(paths.data_dir, paths.backups_dir, paths.apps_dir, paths.logs_dir)
    logger = configure_logging(config)
    try:
        init_result = init_database(paths.database_path, paths.backups_dir)
    except SchemaError as exc:
        logger.error("启动检查失败: %s", exc)
        return _fatal(str(exc), EXIT_NOT_READY)
    except DatabaseError as exc:
        logger.exception("数据库初始化或迁移失败")
        return _fatal(str(exc))
    except Exception:
        logger.exception("数据库初始化或迁移出现未预期错误")
        return _fatal("数据库初始化或迁移失败，详细错误已写入日志")
    db = Database(paths.database_path)
    try:
        admin_initialized = is_admin_initialized(db)
    except Exception:
        logger.exception("检查管理员初始化状态失败")
        return _fatal("检查管理员初始化状态失败，详细错误已写入日志")
    if not admin_initialized:
        logger.warning("启动检查失败: 管理员尚未初始化")
        return _fatal(
            "管理员尚未初始化，请先运行: python3.12 -B -m dataroost init",
            EXIT_NOT_READY,
        )
    if config.server.tls_enabled:
        for label, value in (
            ("tls_certfile", config.server.tls_certfile),
            ("tls_keyfile", config.server.tls_keyfile),
        ):
            if not value or not Path(value).expanduser().is_file():
                message = f"server.{label} 指向的证书/密钥文件不存在: {value}"
                logger.error("启动检查失败: %s", message)
                return _fatal(message)
    if config.ai.ca_file:
        ca_path = Path(config.ai.ca_file).expanduser()
        if not ca_path.is_file():
            message = f"ai.ca_file 指向的 CA 证书文件不存在: {config.ai.ca_file}"
            logger.error("启动检查失败: %s", message)
            return _fatal(message)

    if init_result["applied"]:
        logger.info(
            "数据库迁移完成: previous_version=%d schema_version=%d applied=%d",
            init_result["previous_version"],
            init_result["schema_version"],
            init_result["applied"],
        )
    _warn_if_ai_tls_insecure(db, config, logger)
    app = create_app(config, logger=logger, run_maintenance=True)
    scheme = "https" if config.server.tls_enabled else "http"
    logger.info(
        "DataRoost %s 启动中: %s://%s:%s (apps_origin=%s://%s:%s, data_dir=%s, database=%s, "
        "schema_version=%d, migrations_applied=%d, tls=%s, allowed_hosts=%s, "
        "ai_tls_verify=%s, ai_ca_file_configured=%s, log_file=%s)",
        __version__,
        scheme,
        config.server.host,
        config.server.port,
        scheme,
        config.server.host,
        config.server.effective_apps_port,
        paths.data_dir,
        paths.database_path,
        init_result["schema_version"],
        init_result["applied"],
        config.server.tls_enabled,
        ",".join(config.server.allowed_hosts),
        config.ai.ssl_verify_enabled,
        bool(config.ai.ca_file),
        paths.logs_dir / "dataroost.log",
    )
    run_kwargs: dict[str, object] = {}
    if config.server.tls_enabled:
        run_kwargs["ssl_certfile"] = str(Path(config.server.tls_certfile or "").expanduser())
        run_kwargs["ssl_keyfile"] = str(Path(config.server.tls_keyfile or "").expanduser())
    apps_handle: tuple[object, threading.Thread] | None = None
    try:
        apps_handle = _start_apps_server(config, logger)
        uvicorn.run(
            app,
            host=config.server.host,
            port=config.server.port,
            loop="asyncio",
            http="h11",
            ws="none",
            workers=1,
            reload=False,
            log_config=None,
            access_log=False,
            server_header=False,
            **run_kwargs,
        )
    except _AppsServerStartError as exc:
        logger.error("服务启动失败: %s", exc)
        return _fatal(f"服务启动失败: {exc}")
    except OSError as exc:
        logger.error("服务启动失败: %s", exc)
        return _fatal(f"服务启动失败: {exc}")
    except Exception:
        logger.exception("服务运行失败")
        return _fatal("服务运行失败，详细错误已写入日志")
    finally:
        _stop_apps_server(apps_handle)
    logger.info("DataRoost 服务已停止")
    return EXIT_OK


def _cmd_backup(args: argparse.Namespace) -> int:
    config = _resolve_config(args)
    if not config.paths.database_path.exists():
        return _fatal(
            f"数据库尚未初始化: {config.paths.database_path}\n请先运行: python3.12 -B -m dataroost init",
            EXIT_NOT_READY,
        )
    path = create_backup_and_record(config)
    print(str(path))
    return EXIT_OK


def _cmd_restore(args: argparse.Namespace) -> int:
    config = _resolve_config(args)
    expected = latest_schema_version()
    backup_path = Path(args.backup).expanduser()
    validate_backup_file(backup_path, expected)
    if not args.yes:
        try:
            answer = input(
                "恢复将用备份覆盖当前数据库（当前数据库会先另存为 pre-restore 备份）。\n"
                "请确认服务已停止。输入 yes 继续: "
            )
        except EOFError:
            return _fatal("未获得确认，已取消恢复")
        if answer.strip().lower() not in ("yes", "y"):
            print("已取消恢复。")
            return EXIT_ERROR
    result = restore_database(
        config.paths.database_path,
        backup_path,
        config.paths.backups_dir,
        expected_schema_version=expected,
    )
    print("恢复完成。")
    print(f"  已从备份恢复: {result['restored_from']}")
    if result["safety_backup"]:
        print(f"  恢复前安全备份: {result['safety_backup']}")
    print(f"  当前数据库: {result['database']}")
    print("请重新启动服务: python3.12 -B -m dataroost serve")
    return EXIT_OK


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = float(size)
    units = ("KiB", "MiB", "GiB", "TiB")
    index = 0
    value /= 1024
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    digits = 0 if value >= 100 else 1 if value >= 10 else 2
    return f"{value:.{digits}f} {units[index]}"


def _cmd_vacuum(args: argparse.Namespace) -> int:
    config = _resolve_config(args)
    if not config.paths.database_path.exists():
        return _fatal(
            f"数据库尚未初始化: {config.paths.database_path}\n请先运行: python3.12 -B -m dataroost init",
            EXIT_NOT_READY,
        )
    result = compact_database(config.paths.database_path)
    print("数据库压缩完成。")
    print(
        f"  文件大小: {_format_bytes(result['before_bytes'])} -> "
        f"{_format_bytes(result['after_bytes'])}"
    )
    print(f"  已回收空间: {_format_bytes(result['reclaimed_bytes'])}")
    print(
        f"  页数: {result['pages_before']} -> {result['pages_after']} "
        f"（空闲页 {result['freelist_before']} -> {result['freelist_after']}，页大小 {result['page_size']} B）"
    )
    print("请重新启动服务: python3.12 -B -m dataroost serve")
    return EXIT_OK


def _cmd_create_token(args: argparse.Namespace) -> int:
    config = _resolve_config(args)
    paths = config.paths
    if not paths.database_path.exists():
        return _fatal(
            f"数据库尚未初始化: {paths.database_path}\n请先运行: python3.12 -B -m dataroost init",
            EXIT_NOT_READY,
        )
    db = Database(paths.database_path)
    if not is_admin_initialized(db):
        return _fatal(
            "管理员尚未初始化，请先运行: python3.12 -B -m dataroost init",
            EXIT_NOT_READY,
        )
    expires_at = None
    if args.expires_in_days is not None:
        if args.expires_in_days <= 0:
            return _fatal("--expires-in-days 必须是正整数")
        expires_at = format_iso(utc_now() + timedelta(days=args.expires_in_days))
    collections = args.collection  # None means all collections
    client, token = create_client(
        db,
        name=args.name,
        kind=args.kind,
        collections=collections,
        expires_at=expires_at,
    )
    print(f"客户端 ID: {client.id}")
    print(f"Token（仅显示一次，请妥善保存）: {token}")
    print(f"到期时间（UTC）: {client.expires_at or '永不过期'}")
    return EXIT_OK


def _write_probe(directory: Path) -> tuple[bool, str]:
    try:
        fd, name = tempfile.mkstemp(prefix=".dataroost-check-", dir=str(directory))
        try:
            with open(fd, "wb") as handle:
                handle.write(b"ok")
        finally:
            Path(name).unlink(missing_ok=True)
        return True, ""
    except OSError as exc:
        return False, str(exc)


def _cmd_check(args: argparse.Namespace) -> int:
    lines: list[str] = []
    ok = True

    def report(passed: bool, label: str, detail: str = "") -> None:
        nonlocal ok
        marker = "OK" if passed else "FAIL"
        if not passed:
            ok = False
        suffix = f" - {detail}" if detail else ""
        lines.append(f"[{marker}] {label}{suffix}")

    try:
        config = _resolve_config(args)
    except ConfigError as exc:
        print(f"[FAIL] 配置加载失败 - {exc}")
        return EXIT_ERROR

    report(sys.version_info[:2] >= (3, 12), "Python 版本", sys.version.split()[0])
    report(
        True,
        "配置",
        str(config.config_path) if config.config_file_exists else "使用默认配置",
    )
    report(
        True,
        "监听端口",
        f"管理/同步 {config.server.port}，托管应用 {config.server.effective_apps_port}"
        + (f"（{config.server.apps_public_url}）" if config.server.apps_public_url else ""),
    )
    report(
        True,
        "AI 上游 TLS 证书校验",
        "开启" if config.ai.ssl_verify_enabled else "关闭（默认兼容自签内网模型；可配置 [ai] tls_verify / ca_file）",
    )
    if config.ai.ca_file:
        ca_path = Path(config.ai.ca_file).expanduser()
        report(ca_path.is_file(), "AI 上游 CA 证书文件", str(ca_path))

    paths = config.paths
    dir_exists = paths.data_dir.is_dir()
    report(dir_exists, "数据目录存在", str(paths.data_dir))
    if dir_exists:
        writable, error = _write_probe(paths.data_dir)
        report(writable, "数据目录可写", error)
    report(paths.backups_dir.is_dir(), "备份目录存在", str(paths.backups_dir))
    report(paths.apps_dir.is_dir(), "应用托管目录存在", str(paths.apps_dir))

    info = inspect_database(paths.database_path)
    report(bool(info["exists"]), "数据库文件存在", str(paths.database_path))
    if info["exists"]:
        report(bool(info["openable"]), "数据库可打开", str(info.get("error", "")))
        report(info["integrity"] == "ok", "数据库完整性", str(info["integrity"]))
        schema_ok = info["schema_version"] == info["latest_schema_version"]
        report(schema_ok, "数据库 schema 版本", f"当前 {info['schema_version']} / 需要 {info['latest_schema_version']}")
        report(info["journal_mode"] == "wal", "WAL 模式", str(info["journal_mode"]))
        report(bool(info["admin_initialized"]), "管理员已初始化", "如未初始化请运行 dataroost init")

    issues = scan_package(Path(__file__).resolve().parent)
    report(not issues, "源码导入白名单扫描", f"{len(issues)} 个问题")
    for issue in issues:
        lines.append(f"       {issue}")

    admin_ready = ADMIN_DIR.joinpath("index.html").is_file()
    report(admin_ready, "管理台静态资源", str(ADMIN_DIR))
    sdk_missing = [name for name in sorted(SDK_FILES) if not (SDK_DIR / name).is_file()]
    report(not sdk_missing, "同步 SDK 静态资源", ", ".join(sdk_missing) or str(SDK_DIR))

    for line in lines:
        print(line)
    print("检查结果:", "通过" if ok else "未通过")
    return EXIT_OK if ok else EXIT_ERROR


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return _cmd_init(args)
        if args.command == "serve":
            return _cmd_serve(args)
        if args.command == "backup":
            return _cmd_backup(args)
        if args.command == "restore":
            return _cmd_restore(args)
        if args.command == "vacuum":
            return _cmd_vacuum(args)
        if args.command == "check":
            return _cmd_check(args)
        if args.command == "create-token":
            return _cmd_create_token(args)
        if args.command == "version":
            print(__version__)
            return EXIT_OK
    except ConfigError as exc:
        return _fatal(str(exc))
    except (DatabaseError, BackupError) as exc:
        return _fatal(str(exc))
    except KeyboardInterrupt:
        return 130
    parser.error(f"未知命令: {args.command}")
    return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
