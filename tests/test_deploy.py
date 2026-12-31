"""Static checks for deployment templates (systemd + Docker)."""

from __future__ import annotations

from pathlib import Path

from dataroost.config import load_config

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_systemd_unit_and_config_template():
    unit = (REPO_ROOT / "deploy" / "systemd" / "dataroost.service").read_text(encoding="utf-8")
    expected_lines = (
        "User=dataroost",
        "Group=dataroost",
        "WorkingDirectory=/opt/dataroost",
        "Environment=PYTHONDONTWRITEBYTECODE=1",
        "Environment=XDG_CONFIG_HOME=/etc",
        "Environment=XDG_DATA_HOME=/var/lib",
        "ExecStart=/usr/bin/python3.12 -B -m dataroost serve",
        "Restart=on-failure",
        "StateDirectory=dataroost",
        "StateDirectoryMode=0700",
        "ConfigurationDirectory=dataroost",
        "ProtectSystem=strict",
        "ProtectHome=true",
        "NoNewPrivileges=true",
        "WantedBy=multi-user.target",
    )
    for line in expected_lines:
        assert line in unit.splitlines(), line

    config = load_config(REPO_ROOT / "deploy" / "systemd" / "config.example.toml")
    assert config.server.host == "127.0.0.1"
    assert config.server.port == 8654
    assert config.server.effective_apps_port == 8655
    assert config.server.allowed_hosts == ("127.0.0.1", "localhost")
    assert config.paths.data_dir == Path("/var/lib/dataroost")
    assert config.branding.name == "DataRoost"


def test_docker_templates_and_compose_defaults():
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    for needle in (
        "FROM python:3.12-slim-bookworm",
        '"starlette==1.10.0" "uvicorn==0.58.0"',
        "COPY --chown=0:0 server/dataroost /opt/dataroost/dataroost",
        "COPY --chown=0:0 config.example.toml /opt/dataroost/config.example.toml",
        "COPY --chown=0:0 README.md /opt/dataroost/README.md",
        "COPY --chown=0:0 docs /opt/dataroost/docs",
        "COPY --chown=0:0 LICENSE /opt/dataroost/LICENSE",
        "USER dataroost",
        "EXPOSE 8654 8655",
        "HEALTHCHECK",
        "/api/v1/health",
        'ENTRYPOINT ["python3", "-B", "-m", "dataroost"]',
        'CMD ["serve", "--host", "0.0.0.0", "--port", "8654"]',
    ):
        assert needle in dockerfile, needle

    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for needle in (
        "dockerfile: Dockerfile",
        "PIP_INDEX_URL",
        "127.0.0.1:${DATAROOST_PORT:-8654}:8654",
        "127.0.0.1:${DATAROOST_APPS_PORT:-8655}:8655",
        "dataroost-data:/data",
        "/config/dataroost:ro",
        "no-new-privileges:true",
        "stop_grace_period: 15s",
    ):
        assert needle in compose, needle

    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for pattern in ("deploy", ".git", ".venv", "tests", "**/__pycache__", "**/.env", "**/._*"):
        assert pattern in dockerignore, pattern
    assert "docs" not in dockerignore

    config = load_config(REPO_ROOT / "deploy" / "docker" / "config" / "config.toml.example")
    assert config.server.host == "0.0.0.0"
    assert config.server.effective_apps_port == 8655
    assert config.server.allowed_hosts == ("127.0.0.1", "localhost")
    assert config.paths.data_dir == Path("/data/dataroost")
