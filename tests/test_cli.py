from __future__ import annotations

import io
import json
import re
import sqlite3
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from conftest import BASE_URL, build_config
from dataroost.app import create_app
from dataroost.cli import main
from dataroost.domain.admin import is_admin_initialized, verify_admin_password
from dataroost.storage.db import Database, ensure_data_dirs, init_database, latest_schema_version


def _config_for(data_dir: Path):
    base = build_config(data_dir.parent)
    return replace(base, paths=replace(base.paths, data_dir=data_dir))


def _run_init(data_dir: Path, monkeypatch, password: str = "cli-password-123", extra: list[str] | None = None) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    args = ["--data-dir", str(data_dir), "init", "--password-stdin", *(extra or [])]
    return main(args)


def _make_admin_client(data_dir: Path) -> tuple[TestClient, dict[str, str]]:
    app = create_app(_config_for(data_dir), run_maintenance=False)
    client = TestClient(app, base_url=BASE_URL)
    login = client.post("/api/admin/login", json={"password": "cli-password-123"})
    assert login.status_code == 200, login.text
    return client, {"X-CSRF-Token": login.json()["csrf_token"]}


def _record_payload(db_path: Path, collection: str, record_id: str) -> str | None:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT payload FROM records WHERE collection = ? AND id = ?", (collection, record_id)
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def test_version_and_help(capsys):
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == "0.5.0"
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0


def test_init_creates_dirs_database_and_admin(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert _run_init(data_dir, monkeypatch) == 0
    out = capsys.readouterr().out
    assert "初始化完成" in out
    assert (data_dir / "dataroost.db").is_file()
    for sub in ("backups", "apps", "logs"):
        assert (data_dir / sub).is_dir()
    db = Database(data_dir / "dataroost.db")
    assert is_admin_initialized(db)
    assert verify_admin_password(db, "cli-password-123")
    assert not verify_admin_password(db, "wrong-password")
    # No plaintext password in the database file bytes.
    assert b"cli-password-123" not in (data_dir / "dataroost.db").read_bytes()


def test_init_is_idempotent_and_reset_password(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()
    # Second init without --reset-password does not ask for a password or change it.
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["--data-dir", str(data_dir), "init"]) == 0
    assert "管理员已初始化" in capsys.readouterr().out
    db = Database(data_dir / "dataroost.db")
    assert verify_admin_password(db, "cli-password-123")

    # Reset password; old password stops working and sessions are invalidated.
    app = create_app(_config_for(data_dir), run_maintenance=False)
    with TestClient(app, base_url=BASE_URL) as client:
        login = client.post("/api/admin/login", json={"password": "cli-password-123"})
        assert login.status_code == 200
        assert client.get("/api/admin/session").status_code == 200
        assert _run_init(data_dir, monkeypatch, password="new-password-456", extra=["--reset-password"]) == 0
        assert client.get("/api/admin/session").status_code == 401
    assert verify_admin_password(db, "new-password-456")
    assert not verify_admin_password(db, "cli-password-123")


def test_init_password_policy_and_confirmations(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    # Too short via stdin.
    assert _run_init(data_dir, monkeypatch, password="short") == 1
    assert "至少" in capsys.readouterr().err
    assert not is_admin_initialized(Database(data_dir / "dataroost.db"))

    # Interactive path: mismatch then match.
    passwords = iter(["valid-password-1", "different-password"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(passwords))
    assert main(["--data-dir", str(data_dir), "init"]) == 1
    assert "不一致" in capsys.readouterr().err

    passwords = iter(["valid-password-1", "valid-password-1"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(passwords))
    assert main(["--data-dir", str(data_dir), "init"]) == 0
    assert verify_admin_password(Database(data_dir / "dataroost.db"), "valid-password-1")


def test_options_can_be_given_after_subcommand(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    monkeypatch.setattr("sys.stdin", io.StringIO("after-subcommand-pw\n"))
    assert main(["init", "--data-dir", str(data_dir), "--password-stdin"]) == 0
    assert (data_dir / "dataroost.db").is_file()
    capsys.readouterr()
    assert main(["check", "--data-dir", str(data_dir)]) == 0


def test_check_reports_failures_and_success(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    # Uninitialized state: check must fail and not create the data directory.
    assert main(["--data-dir", str(data_dir), "check"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "数据目录存在" in out
    assert not data_dir.exists()

    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()
    assert main(["--data-dir", str(data_dir), "check"]) == 0
    out = capsys.readouterr().out
    assert "[FAIL]" not in out
    assert "检查结果: 通过" in out
    for label in ("Python 版本", "数据库 schema 版本", "WAL 模式", "管理员已初始化", "源码导入白名单扫描"):
        assert label in out

    # Invalid explicit config fails.
    bad_config = tmp_path / "bad.toml"
    bad_config.write_text("[server]\nport = 0\n", encoding="utf-8")
    assert main(["--config", str(bad_config), "--data-dir", str(data_dir), "check"]) == 1
    assert "配置" in capsys.readouterr().out

    missing_config = tmp_path / "missing.toml"
    assert main(["--config", str(missing_config), "--data-dir", str(data_dir), "check"]) == 1
    assert "配置文件不存在" in capsys.readouterr().out


def test_backup_and_restore_round_trip(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()
    client, headers = _make_admin_client(data_dir)
    with client:
        created = client.post(
            "/api/admin/collections", json={"name": "todo.tasks", "mode": "doc"}, headers=headers
        )
        assert created.status_code == 201
        put = client.put(
            "/api/admin/collections/todo.tasks/records/r1",
            json={"base_rev": 0, "payload": {"v": 1}, "mutation_id": "put-0000-0001"},
            headers=headers,
        )
        assert put.status_code == 200

        assert main(["--data-dir", str(data_dir), "backup"]) == 0
        backup_path = Path(capsys.readouterr().out.strip())
        assert backup_path.is_file()
        assert backup_path.name.startswith("dataroost-")
        assert _record_payload(data_dir / "dataroost.db", "todo.tasks", "r1") == '{"v":1}'

        updated = client.put(
            "/api/admin/collections/todo.tasks/records/r1",
            json={"base_rev": 1, "payload": {"v": 2}, "mutation_id": "put-0000-0002"},
            headers=headers,
        )
        assert updated.status_code == 200
        assert _record_payload(data_dir / "dataroost.db", "todo.tasks", "r1") == '{"v":2}'

    # Cancelled restore leaves data untouched.
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    assert main(["--data-dir", str(data_dir), "restore", str(backup_path)]) == 1
    assert "已取消" in capsys.readouterr().out
    assert _record_payload(data_dir / "dataroost.db", "todo.tasks", "r1") == '{"v":2}'

    # Confirmed restore rolls back to v1 and writes a pre-restore safety backup.
    assert main(["--data-dir", str(data_dir), "restore", str(backup_path), "--yes"]) == 0
    out = capsys.readouterr().out
    assert "恢复完成" in out
    assert _record_payload(data_dir / "dataroost.db", "todo.tasks", "r1") == '{"v":1}'
    safety = list((data_dir / "backups").glob("pre-restore-*.db"))
    assert len(safety) == 1
    assert _record_payload(safety[0], "todo.tasks", "r1") == '{"v":2}'

    # Invalid backup and unknown file are rejected.
    bogus = tmp_path / "bogus.db"
    bogus.write_bytes(b"not sqlite")
    assert main(["--data-dir", str(data_dir), "restore", str(bogus), "--yes"]) == 1
    assert "错误" in capsys.readouterr().err
    assert main(["--data-dir", str(data_dir), "restore", str(tmp_path / "missing.db"), "--yes"]) == 1
    assert "错误" in capsys.readouterr().err

    # Wrong schema version backup is rejected.
    wrong_schema = tmp_path / "wrong-schema.db"
    conn = sqlite3.connect(wrong_schema)
    conn.execute("PRAGMA user_version = 99")
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.close()
    assert main(["--data-dir", str(data_dir), "restore", str(wrong_schema), "--yes"]) == 1
    assert "schema 版本" in capsys.readouterr().err


def test_backup_requires_initialized_database(tmp_path, capsys):
    data_dir = tmp_path / "empty"
    assert main(["--data-dir", str(data_dir), "backup"]) == 2
    assert "初始化" in capsys.readouterr().err


def test_vacuum_compacts_database(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()
    client, headers = _make_admin_client(data_dir)
    with client:
        created = client.post(
            "/api/admin/collections", json={"name": "tmp.big", "mode": "doc"}, headers=headers
        )
        assert created.status_code == 201
        put = client.put(
            "/api/admin/collections/tmp.big/records/r1",
            json={
                "base_rev": 0,
                "payload": {"text": "x" * 120_000},
                "mutation_id": "put-0000-0001",
            },
            headers=headers,
        )
        assert put.status_code == 200
        deleted = client.delete("/api/admin/collections/tmp.big", headers=headers)
        assert deleted.status_code == 200

    db_path = data_dir / "dataroost.db"
    before_size = db_path.stat().st_size
    conn = sqlite3.connect(db_path)
    freelist_before = conn.execute("PRAGMA freelist_count").fetchone()[0]
    conn.close()
    assert freelist_before > 0

    assert main(["--data-dir", str(data_dir), "vacuum"]) == 0
    out = capsys.readouterr().out
    assert "数据库压缩完成" in out
    assert "文件大小" in out and "已回收空间" in out and "空闲页" in out
    assert db_path.stat().st_size < before_size
    assert (db_path.stat().st_mode & 0o777) == 0o600

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA freelist_count").fetchone()[0] == 0
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_schema_version()
    finally:
        conn.close()
    db = Database(db_path)
    assert is_admin_initialized(db)

    assert main(["--data-dir", str(tmp_path / "empty"), "vacuum"]) == 2
    assert "初始化" in capsys.readouterr().err


def test_create_token_command(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert main(["--data-dir", str(data_dir), "create-token", "--name", "x"]) == 2
    capsys.readouterr()
    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()
    assert (
        main(
            [
                "--data-dir",
                str(data_dir),
                "create-token",
                "--name",
                "脚本客户端",
                "--kind",
                "extension",
                "--collection",
                "todo.tasks",
                "--collection",
                "kv.items",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    token_match = re.search(r"dr_[A-Za-z0-9_-]+", out)
    client_match = re.search(r"cl_[0-9a-f]+", out)
    assert token_match and client_match
    token = token_match.group(0)

    conn = sqlite3.connect(data_dir / "dataroost.db")
    row = conn.execute(
        "SELECT kind, collections_json, token_hint FROM clients WHERE id = ?", (client_match.group(0),)
    ).fetchone()
    conn.close()
    assert row[0] == "extension"
    assert json.loads(row[1]) == ["todo.tasks", "kv.items"]
    assert row[2] == token[:10]

    assert "到期时间" in out
    app = create_app(_config_for(data_dir), run_maintenance=False)
    with TestClient(app, base_url=BASE_URL) as http:
        response = http.get("/api/v1/meta", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200

    # CLI can also set an expiry in days.
    assert (
        main(
            [
                "--data-dir",
                str(data_dir),
                "create-token",
                "--name",
                "临时脚本客户端",
                "--expires-in-days",
                "7",
            ]
        )
        == 0
    )
    expiring_out = capsys.readouterr().out
    expiring_match = re.search(r"cl_[0-9a-f]+", expiring_out)
    assert expiring_match
    assert "到期时间（UTC）: 20" in expiring_out
    conn = sqlite3.connect(data_dir / "dataroost.db")
    expires_at = conn.execute(
        "SELECT expires_at FROM clients WHERE id = ?", (expiring_match.group(0),)
    ).fetchone()[0]
    conn.close()
    assert expires_at is not None and expires_at.endswith("Z")
    assert (
        main(
            [
                "--data-dir",
                str(data_dir),
                "create-token",
                "--name",
                "bad",
                "--expires-in-days",
                "0",
            ]
        )
        == 1
    )
    assert "正整数" in capsys.readouterr().err


def _stub_apps_server(monkeypatch) -> dict[str, object]:
    captured: dict[str, object] = {}

    def fake_start(config, logger):
        captured["apps_config"] = config
        captured["apps_logger"] = logger
        server = SimpleNamespace(should_exit=False)
        thread = SimpleNamespace(join=lambda timeout=None: None)
        captured["apps_handle"] = (server, thread)
        return server, thread

    monkeypatch.setattr("dataroost.cli._start_apps_server", fake_start)
    return captured


def test_serve_validates_initialization_and_locks_uvicorn(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert main(["--data-dir", str(data_dir), "serve"]) == 2
    assert "初始化" in capsys.readouterr().err

    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()

    captured: dict[str, object] = {}
    stub = _stub_apps_server(monkeypatch)

    def fake_run(app, **kwargs):
        captured["app"] = app
        captured.update(kwargs)

    monkeypatch.setattr("uvicorn.run", fake_run)
    assert main(["--data-dir", str(data_dir), "serve", "--host", "127.0.0.1", "--port", "9001"]) == 0
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 9001
    apps_config = stub["apps_config"]
    assert apps_config.server.port == 9001
    assert apps_config.server.effective_apps_port == 9002
    assert stub["apps_handle"][0].should_exit is True
    assert captured["loop"] == "asyncio"
    assert captured["http"] == "h11"
    assert captured["ws"] == "none"
    assert captured["workers"] == 1
    assert captured["reload"] is False
    assert captured["log_config"] is None
    assert captured["access_log"] is False
    assert "ssl_certfile" not in captured
    log_path = data_dir / "logs" / "dataroost.log"
    assert log_path.is_file()
    log_text = log_path.read_text(encoding="utf-8")
    assert "启动中:" in log_text
    assert "schema_version=" in log_text
    assert "log_file=" in log_text
    assert "服务已停止" in log_text

    # TLS files missing -> clear error before starting uvicorn.
    tls_config = tmp_path / "tls.toml"
    tls_config.write_text(
        '[server]\ntls_certfile = "/nonexistent/cert.pem"\ntls_keyfile = "/nonexistent/key.pem"\n',
        encoding="utf-8",
    )
    captured.clear()
    assert main(["--config", str(tls_config), "--data-dir", str(data_dir), "serve"]) == 1
    assert "不存在" in capsys.readouterr().err
    assert not captured


def test_serve_unexpected_failure_is_logged(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()

    def failing_run(_app, **_kwargs):
        raise RuntimeError("boom-startup")

    _stub_apps_server(monkeypatch)
    monkeypatch.setattr("uvicorn.run", failing_run)
    assert main(["--data-dir", str(data_dir), "serve"]) == 1
    captured = capsys.readouterr()
    assert "服务运行失败" in captured.err
    log_text = (data_dir / "logs" / "dataroost.log").read_text(encoding="utf-8")
    assert "服务运行失败" in log_text
    assert "RuntimeError: boom-startup" in log_text


def test_serve_passes_tls_files_when_present(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cert.write_text("dummy-cert", encoding="utf-8")
    key.write_text("dummy-key", encoding="utf-8")
    config = tmp_path / "tls.toml"
    config.write_text(
        f'[server]\ntls_certfile = "{cert}"\ntls_keyfile = "{key}"\n', encoding="utf-8"
    )
    captured: dict[str, object] = {}
    _stub_apps_server(monkeypatch)
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: captured.update(kwargs))
    assert main(["--config", str(config), "--data-dir", str(data_dir), "serve"]) == 0
    assert captured["ssl_certfile"] == str(cert)
    assert captured["ssl_keyfile"] == str(key)


def test_serve_rejects_port_conflict_missing_ca_and_warns_insecure_ai_tls(
    tmp_path, monkeypatch, capsys
):
    data_dir = tmp_path / "data"
    assert _run_init(data_dir, monkeypatch) == 0
    capsys.readouterr()
    _stub_apps_server(monkeypatch)
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: None)

    conflict = tmp_path / "conflict.toml"
    conflict.write_text("[server]\napps_port = 9100\n", encoding="utf-8")
    assert (
        main(
            [
                "--config",
                str(conflict),
                "--data-dir",
                str(data_dir),
                "serve",
                "--port",
                "9100",
            ]
        )
        == 1
    )
    assert "不能与 server.port 相同" in capsys.readouterr().err

    missing_ca = tmp_path / "missing-ca.toml"
    missing_ca.write_text('[ai]\nca_file = "/nonexistent/ca.pem"\n', encoding="utf-8")
    assert main(["--config", str(missing_ca), "--data-dir", str(data_dir), "serve"]) == 1
    assert "CA 证书文件不存在" in capsys.readouterr().err

    # Configure an HTTPS AI endpoint while verification is disabled -> startup warning.
    app = create_app(_config_for(data_dir), run_maintenance=False)
    with TestClient(app, base_url=BASE_URL) as client:
        login = client.post("/api/admin/login", json={"password": "cli-password-123"})
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        saved = client.put(
            "/api/admin/ai/settings",
            json={
                "base_url": "https://model.example/v1",
                "models": ["m1"],
                "default_model": "m1",
            },
            headers=headers,
        )
        assert saved.status_code == 200
    assert main(["--data-dir", str(data_dir), "serve"]) == 0
    log_text = (data_dir / "logs" / "dataroost.log").read_text(encoding="utf-8")
    assert "AI 上游 HTTPS 证书校验未开启" in log_text
    assert "ai_tls_verify=False" in log_text


def test_init_database_directly_for_restore_helpers(tmp_path):
    data_dir = tmp_path / "direct"
    ensure_data_dirs(data_dir, data_dir / "backups", data_dir / "apps", data_dir / "logs")
    result = init_database(data_dir / "dataroost.db", data_dir / "backups")
    assert result["schema_version"] == latest_schema_version()
