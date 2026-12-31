"""Shared pytest fixtures for backend tests."""

from __future__ import annotations

import itertools
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from dataroost.app import create_app, create_apps_app
from dataroost.config import (
    AppConfig,
    default_config,
)
from dataroost.domain.admin import set_admin_password
from dataroost.storage.db import Database, ensure_data_dirs, init_database

ADMIN_PASSWORD = "admin-password-123"
BASE_URL = "http://127.0.0.1:8654"
APPS_BASE_URL = "http://127.0.0.1:8655"
_counter = itertools.count()


def build_config(
    root: Path,
    *,
    server: dict[str, Any] | None = None,
    limits: dict[str, Any] | None = None,
    retention: dict[str, Any] | None = None,
    auth: dict[str, Any] | None = None,
    branding: dict[str, Any] | None = None,
    ai: dict[str, Any] | None = None,
) -> AppConfig:
    base = default_config(root / "data")
    return replace(
        base,
        server=replace(base.server, **server) if server else base.server,
        limits=replace(base.limits, **limits) if limits else base.limits,
        retention=replace(base.retention, **retention) if retention else base.retention,
        auth=replace(base.auth, **auth) if auth else base.auth,
        branding=replace(base.branding, **branding) if branding else base.branding,
        ai=replace(base.ai, **ai) if ai else base.ai,
    )


class Env:
    def __init__(
        self,
        config: AppConfig,
        app: Any,
        client: TestClient,
        apps_app: Any,
        apps_client: TestClient,
        init_admin: bool,
    ) -> None:
        self.config = config
        self.app = app
        self.client = client
        self.apps_app = apps_app
        self.apps_client = apps_client
        self.db = Database(config.paths.database_path)
        self.admin_headers: dict[str, str] = {}
        self.init_admin = init_admin

    # -- admin helpers -----------------------------------------------------
    def login(self, password: str = ADMIN_PASSWORD) -> dict[str, str]:
        response = self.client.post("/api/admin/login", json={"password": password})
        assert response.status_code == 200, response.text
        data = response.json()
        self.admin_headers = {"X-CSRF-Token": data["csrf_token"]}
        return self.admin_headers

    def admin_client(self) -> dict[str, str]:
        if not self.admin_headers:
            self.login()
        return self.admin_headers

    def create_collection(self, name: str, mode: str = "doc", schema_version: int = 1) -> dict[str, Any]:
        headers = self.admin_client()
        response = self.client.post(
            "/api/admin/collections",
            json={"name": name, "mode": mode, "schema_version": schema_version},
            headers=headers,
        )
        assert response.status_code == 201, response.text
        return response.json()["collection"]

    def create_client(
        self,
        name: str = "test-client",
        kind: str = "app",
        collections: list[str] | None = None,
    ) -> tuple[dict[str, Any], str]:
        headers = self.admin_client()
        response = self.client.post(
            "/api/admin/clients",
            json={"name": name, "kind": kind, "collections": collections},
            headers=headers,
        )
        assert response.status_code == 201, response.text
        data = response.json()
        return data["client"], data["token"]

    # -- sync helpers ------------------------------------------------------
    @staticmethod
    def auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def put_collection(self, token: str, name: str, mode: str = "doc") -> Any:
        return self.client.put(
            f"/api/v1/collections/{name}",
            json={"mode": mode},
            headers=self.auth(token),
        )

    def batch(self, token: str, mutations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        response = self.client.post(
            "/api/v1/batch", json={"mutations": mutations}, headers=self.auth(token)
        )
        assert response.status_code == 200, response.text
        return response.json()["results"]

    def changes(self, token: str, name: str, *, since: int = 0, until: int | None = None, limit: int | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"since": since}
        if until is not None:
            params["until"] = until
        if limit is not None:
            params["limit"] = limit
        response = self.client.get(
            f"/api/v1/collections/{name}/changes", params=params, headers=self.auth(token)
        )
        assert response.status_code == 200, response.text
        return response.json()

    def record(self, collection: str, record_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT collection, id, payload, rev, seq, deleted, updated_at, updated_by "
                "FROM records WHERE collection = ? AND id = ?",
                (collection, record_id),
            ).fetchone()
        if row is None:
            return None
        import json

        return {
            "collection": row["collection"],
            "id": row["id"],
            "payload": None if row["deleted"] else json.loads(row["payload"]),
            "rev": row["rev"],
            "seq": row["seq"],
            "deleted": bool(row["deleted"]),
            "updated_at": row["updated_at"],
            "updated_by": row["updated_by"],
        }

    def versions(self, collection: str, record_id: str) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT rev, payload, deleted, op FROM record_versions "
                "WHERE collection = ? AND record_id = ? ORDER BY rev ASC",
                (collection, record_id),
            ).fetchall()
        import json

        return [
            {
                "rev": row["rev"],
                "payload": None if row["deleted"] else json.loads(row["payload"]),
                "deleted": bool(row["deleted"]),
                "op": row["op"],
            }
            for row in rows
        ]


@pytest.fixture
def make_env(tmp_path: Path):
    stack = ExitStack()

    def _make(
        *,
        server: dict[str, Any] | None = None,
        limits: dict[str, Any] | None = None,
        retention: dict[str, Any] | None = None,
        auth: dict[str, Any] | None = None,
        branding: dict[str, Any] | None = None,
        ai: dict[str, Any] | None = None,
        init_admin: bool = True,
        run_maintenance: bool = False,
        password: str = ADMIN_PASSWORD,
    ) -> Env:
        config = build_config(
            tmp_path / f"case-{next(_counter)}",
            server=server,
            limits=limits,
            retention=retention,
            auth=auth,
            branding=branding,
            ai=ai,
        )
        paths = config.paths
        ensure_data_dirs(paths.data_dir, paths.backups_dir, paths.apps_dir, paths.logs_dir)
        init_database(paths.database_path, paths.backups_dir)
        db = Database(paths.database_path)
        if init_admin:
            set_admin_password(db, password)
        app = create_app(config, run_maintenance=run_maintenance)
        client = stack.enter_context(TestClient(app, base_url=BASE_URL))
        apps_app = create_apps_app(config)
        apps_base_url = f"http://127.0.0.1:{config.server.effective_apps_port}"
        apps_client = stack.enter_context(TestClient(apps_app, base_url=apps_base_url))
        return Env(config, app, client, apps_app, apps_client, init_admin)

    yield _make
    stack.close()


@pytest.fixture
def env(make_env) -> Env:
    return make_env()


def mutation(
    mutation_id: str,
    *,
    collection: str = "todo.tasks",
    record_id: str = "task-1",
    op: str = "put",
    base_rev: int = 0,
    payload: Any = ...,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "mutation_id": mutation_id,
        "collection": collection,
        "id": record_id,
        "op": op,
        "base_rev": base_rev,
    }
    if op == "put" and payload is not ...:
        data["payload"] = payload
    elif op == "put" and payload is ...:
        data["payload"] = {"v": 1}
    if op == "delete" and payload is not ...:
        data["payload"] = payload
    return data
