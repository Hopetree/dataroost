"""End-to-end release build, gate and zero-install smoke tests (development env)."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tools import build_release, scan_release  # noqa: E402

VERSION = "0.6.1"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_get(url: str, timeout: float = 5.0) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read()


def test_build_release_archive_and_scan(tmp_path):
    release_dir, archive = build_release.build_release(tmp_path / "dist")
    assert release_dir.name == f"dataroost-{VERSION}"
    assert archive.is_file()
    assert release_dir.is_dir()

    checksum_file = archive.parent / "SHA256SUMS"
    expected_line = (
        hashlib.sha256(archive.read_bytes()).hexdigest() + f"  {archive.name}\n"
    )
    assert checksum_file.read_text(encoding="utf-8") == expected_line

    # Required files.
    for relative in (
        "dataroost/__init__.py",
        "dataroost/__main__.py",
        "dataroost/web/admin/index.html",
        "dataroost/web/sdk/dataroost-sync.esm.js",
        "dataroost/web/sdk/dataroost-sync.iife.js",
        "dataroost/storage/migrations/0001_init.sql",
        "dataroost/storage/migrations/0002_client_expiry.sql",
        "dataroost/storage/migrations/0003_ai.sql",
        "dataroost/storage/migrations/0004_ai_prompts.sql",
        "tools/runtime_gate.py",
        "tools/scan_release.py",
        "deploy/systemd/dataroost.service",
        "deploy/systemd/config.example.toml",
        "config.example.toml",
        "README.md",
        "RUNBOOK.md",
        "DEPLOYMENT.md",
        "AI_CAPABILITIES.md",
        "PROTOCOL.md",
        "ARCHITECTURE.md",
        "DEVELOPMENT.md",
        "INTEGRATION_EXTENSION.md",
        "INTEGRATION_HTML.md",
        "CHANGELOG.md",
        "LICENSE.txt",
    ):
        assert (release_dir / relative).is_file(), relative

    # Only whitelisted text files, no executable bits, no pycache.
    for path in release_dir.rglob("*"):
        if path.is_dir():
            assert path.name not in {"__pycache__", "node_modules", ".git"}
            continue
        assert path.suffix.lower() in scan_release.ALLOWED_EXTENSIONS, path
        assert (path.stat().st_mode & 0o111) == 0, path
    assert not list(release_dir.rglob("*.pyc"))
    # build_release.py itself is a development tool and not shipped.
    assert not (release_dir / "tools" / "build_release.py").exists()

    issues = scan_release.scan_release(release_dir)
    assert issues == [], [str(issue) for issue in issues]

    # Archive extracts to the same tree and passes the scan again.
    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with tarfile.open(archive, "r:gz") as tar:
        names = tar.getnames()
        tar.extractall(extract_dir, filter="data")
    assert all(name == f"dataroost-{VERSION}" or name.startswith(f"dataroost-{VERSION}/") for name in names)
    extracted = extract_dir / f"dataroost-{VERSION}"
    assert scan_release.scan_release(extracted) == []


def test_build_release_prunes_old_versions_keeping_current_and_previous(tmp_path):
    out_dir = tmp_path / "dist"
    out_dir.mkdir()
    for old_version in ("0.4.0", "0.5.0", "0.6.0"):
        (out_dir / f"dataroost-{old_version}").mkdir()
        (out_dir / f"dataroost-{old_version}.tar.gz").write_text("old", encoding="utf-8")
    (out_dir / "notes.txt").write_text("keep", encoding="utf-8")

    release_dir, archive = build_release.build_release(out_dir)
    assert release_dir.name == f"dataroost-{VERSION}"
    assert archive.is_file()

    names = {path.name for path in out_dir.iterdir()}
    assert names == {
        f"dataroost-{VERSION}",
        f"dataroost-{VERSION}.tar.gz",
        "dataroost-0.6.0",
        "dataroost-0.6.0.tar.gz",
        "SHA256SUMS",
        "notes.txt",
    }


def test_release_runtime_gate_cli_and_serve_smoke(tmp_path):
    release_dir, _archive = build_release.build_release(tmp_path / "dist")
    extract_dir = tmp_path / "unpack"
    extract_dir.mkdir()
    with tarfile.open(tmp_path / "dist" / f"dataroost-{VERSION}.tar.gz", "r:gz") as tar:
        tar.extractall(extract_dir, filter="data")
    app_dir = extract_dir / f"dataroost-{VERSION}"

    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["XDG_DATA_HOME"] = str(tmp_path / "xdg-data")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg-config")
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    # 1) Runtime gate from the unpacked directory, with a saved report.
    report_path = tmp_path / "gate-report.txt"
    gate = subprocess.run(
        [
            sys.executable,
            "-B",
            "tools/runtime_gate.py",
            "--root",
            ".",
            "--report",
            str(report_path),
        ],
        cwd=app_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert gate.returncode == 0, gate.stdout + gate.stderr
    assert "RESULT: PASS" in gate.stdout
    assert "7/7 checks passed" in gate.stdout
    assert report_path.is_file() and "RESULT: PASS" in report_path.read_text(encoding="utf-8")
    assert "运行期模块追踪" in gate.stdout
    assert "uvicorn.protocols.http.h11_impl" in gate.stdout

    # 2) init --password-stdin + check + backup from the unpacked release.
    init = subprocess.run(
        [sys.executable, "-B", "-m", "dataroost", "init", "--password-stdin"],
        cwd=app_dir,
        env=env,
        input="release-smoke-password\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert init.returncode == 0, init.stdout + init.stderr
    check = subprocess.run(
        [sys.executable, "-B", "-m", "dataroost", "check"],
        cwd=app_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert check.returncode == 0, check.stdout + check.stderr
    assert "检查结果: 通过" in check.stdout

    port = _free_port()
    apps_port = _free_port()
    while apps_port == port:
        apps_port = _free_port()
    demo_dir = tmp_path / "xdg-data" / "dataroost" / "apps" / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    (demo_dir / "index.html").write_text("<h1>release hosted demo</h1>", encoding="utf-8")
    serve_config = tmp_path / "release-config.toml"
    serve_config.write_text(
        f"[server]\nport = {port}\napps_port = {apps_port}\n", encoding="utf-8"
    )
    server = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "dataroost",
            "--config",
            str(serve_config),
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=app_dir,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        apps_base = f"http://127.0.0.1:{apps_port}"
        deadline = time.time() + 20
        while time.time() < deadline:
            if server.poll() is not None:
                out, err = server.communicate()
                raise AssertionError(f"serve exited early: {out}\n{err}")
            try:
                status, body = _http_get(f"{base}/api/v1/health")
                apps_status, _ = _http_get(f"{apps_base}/api/v1/health")
                if status == 200 and apps_status == 200:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise AssertionError("release server did not become healthy in time")

        health = json.loads(body.decode("utf-8"))
        assert health == {"status": "ok", "version": VERSION}

        status, admin_html = _http_get(f"{base}/admin/")
        assert status == 200 and b"DataRoost" in admin_html
        status, sdk_js = _http_get(f"{base}/sdk/dataroost-sync.iife.js")
        assert status == 200 and b"Dataroost" in sdk_js and b"createClient" in sdk_js
        status, apps_sdk = _http_get(f"{apps_base}/sdk/dataroost-sync.iife.js")
        assert status == 200 and b"createClient" in apps_sdk
        status, demo_html = _http_get(f"{apps_base}/apps/demo/")
        assert status == 200 and b"release hosted demo" in demo_html
        # Legacy main-origin /apps URL redirects to the isolated apps origin.
        status, redirected_demo = _http_get(f"{base}/apps/demo/")
        assert status == 200 and b"release hosted demo" in redirected_demo
        # Admin API is never mounted on the apps origin.
        try:
            _http_get(f"{apps_base}/api/admin/session")
            raise AssertionError("expected 404 on apps origin")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
        # Unauthenticated admin API returns JSON 401 after init.
        try:
            _http_get(f"{base}/api/admin/session")
            raise AssertionError("expected 401")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
            payload = json.loads(exc.read().decode("utf-8"))
            assert payload["error"]["code"] == "unauthorized"

        # Headless admin login against the release server to create a token.
        login_req = urllib.request.Request(
            f"{base}/api/admin/login",
            data=json.dumps({"password": "release-smoke-password"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(login_req, timeout=5) as resp:
            login_data = json.loads(resp.read().decode("utf-8"))
            cookie = resp.headers["Set-Cookie"].split(";", 1)[0]
        assert login_data["authenticated"] is True
        csrf = login_data["csrf_token"]
        coll_req = urllib.request.Request(
            f"{base}/api/admin/collections",
            data=json.dumps({"name": "smoke.tasks", "mode": "doc"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": cookie, "X-CSRF-Token": csrf},
            method="POST",
        )
        with urllib.request.urlopen(coll_req, timeout=5) as resp:
            assert resp.status == 201
        client_req = urllib.request.Request(
            f"{base}/api/admin/clients",
            data=json.dumps({"name": "smoke", "kind": "app", "collections": None}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": cookie, "X-CSRF-Token": csrf},
            method="POST",
        )
        with urllib.request.urlopen(client_req, timeout=5) as resp:
            token = json.loads(resp.read().decode("utf-8"))["token"]
        assert token.startswith("dr_")

        batch_req = urllib.request.Request(
            f"{base}/api/v1/batch",
            data=json.dumps(
                {
                    "mutations": [
                        {
                            "mutation_id": "smoke-mutation-0001",
                            "collection": "smoke.tasks",
                            "id": "t1",
                            "op": "put",
                            "base_rev": 0,
                            "payload": {"title": "release smoke", "中文": True},
                        }
                    ]
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            method="POST",
        )
        with urllib.request.urlopen(batch_req, timeout=5) as resp:
            results = json.loads(resp.read().decode("utf-8"))["results"]
        assert results[0]["status"] == "applied" and results[0]["record"]["rev"] == 1
    finally:
        server.terminate()
        try:
            server.wait(timeout=8)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)

    # 3) The release directory remains free of .pyc / __pycache__.
    assert not list(app_dir.rglob("*.pyc"))
    assert not list(app_dir.rglob("__pycache__"))
    assert scan_release.scan_release(app_dir) == []
