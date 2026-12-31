from __future__ import annotations

from pathlib import Path

import pytest

from dataroost.config import (
    ConfigError,
    default_config_path,
    default_data_dir,
    load_config,
    parse_config_data,
    public_config,
    with_overrides,
)


def test_default_paths_respect_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "dat"))
    assert default_config_path() == tmp_path / "cfg" / "dataroost" / "config.toml"
    assert default_data_dir() == tmp_path / "dat" / "dataroost"


def test_missing_default_config_falls_back_to_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "missing"))
    config = load_config()
    assert config.config_file_exists is False
    assert config.server.port == 8654
    assert config.paths.data_dir.name == "dataroost"


def test_explicit_missing_config_raises(tmp_path):
    with pytest.raises(ConfigError, match="配置文件不存在"):
        load_config(tmp_path / "nope.toml")


def test_load_valid_toml_and_relative_data_dir(tmp_path):
    cfg_dir = tmp_path / "conf"
    cfg_dir.mkdir()
    path = cfg_dir / "config.toml"
    path.write_text(
        """
[server]
host = "0.0.0.0"
port = 9000
allowed_hosts = ["127.0.0.1", "box.local"]
cors_allowed_origins = ["http://localhost:3000/"]

[paths]
data_dir = "../mydata"

[limits]
max_batch_items = 20

[retention]
versions_per_record = 5
tombstone_retention_days = 10
mutation_retention_days = 10
maintenance_interval_hours = 1.5

[auth]
admin_session_ttl_hours = 12

[branding]
name = "  Acme Data  "
description = " 团队数据中枢 "
""",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.server.port == 9000
    assert config.server.effective_apps_port == 9001
    assert config.server.cors_allowed_origins == ("http://localhost:3000",)
    assert config.paths.data_dir == (cfg_dir / "../mydata").resolve()
    assert config.limits.max_batch_items == 20
    assert config.retention.versions_per_record == 5
    assert config.retention.maintenance_interval_hours == 1.5
    assert config.auth.admin_session_ttl_hours == 12.0
    assert config.branding.name == "Acme Data"
    assert config.branding.description == "团队数据中枢"
    assert config.config_file_exists is True


@pytest.mark.parametrize(
    "toml_text,message",
    [
        ('[server]\nunknown = 1\n', "未知配置项"),
        ("[bogus]\nx = 1\n", "未知配置项"),
        ("[server]\nport = 0\n", "1-65535"),
        ("[server]\nport = true\n", "整数"),
        ("[server]\napps_port = 0\n", "1-65535"),
        ("[server]\napps_port = 8654\n", "不能与 server.port 相同"),
        ("[server]\nport = 65535\n", "apps_port 必须在 1-65535 之间"),
        ('[server]\napps_public_url = "ftp://host:1"\n', "http\\(s\\) 来源"),
        ('[server]\napps_public_url = "http://host:8655/path"\n', "http\\(s\\) 来源"),
        ('[server]\napps_public_url = ""\n', "不能为空"),
        ("[ai]\ntls_verify = 1\n", "布尔值"),
        ('[ai]\nca_file = ""\n', "不能为空"),
        ("[ai]\nunknown = true\n", "未知配置项"),
        ('[server]\nhost = ""\n', "server.host"),
        ('[server]\nallowed_hosts = []\n', "不能为空"),
        ('[server]\ncors_allowed_origins = ["*"]\n', "通配符"),
        ('[server]\ncors_allowed_origins = ["localhost"]\n', "来源"),
        ('[server]\ntls_certfile = "/tmp/a.pem"\n', "同时配置"),
        ("[limits]\nmax_payload_bytes = 0\n", "大于 0"),
        ("[limits]\npull_page_size = 100\npull_page_size_max = 50\n", "不能大于"),
        (
            "[retention]\ntombstone_retention_days = 100\nmutation_retention_days = 90\n",
            "不得小于",
        ),
        ("[auth]\nadmin_session_ttl_hours = 0\n", "大于 0"),
        ('[branding]\nname = ""\n', "branding.name"),
        ('[branding]\nname = 123\n', "字符串"),
        ('[branding]\nname = "' + "x" * 33 + '"\n', "不能超过 32"),
        ('[branding]\ndescription = "' + "x" * 81 + '"\n', "不能超过 80"),
        ('[branding]\ndescription = "line1\\nline2"\n', "控制字符"),
        ("[branding]\nunknown = 1\n", "未知配置项"),
    ],
)
def test_invalid_config_rejected(toml_text, message):
    import tomllib

    with pytest.raises(ConfigError, match=message):
        parse_config_data(tomllib.loads(toml_text))


def test_with_overrides_and_public_config(tmp_path):
    config = parse_config_data({})
    overridden = with_overrides(config, data_dir=tmp_path / "d")
    assert overridden.paths.data_dir == tmp_path / "d"
    public = public_config(overridden)
    assert public["limits"]["max_payload_bytes"] == 524288
    assert public["limits"]["max_request_bytes"] == 4194304
    assert public["limits"]["max_app_upload_bytes"] == 52428800
    assert public["retention"]["versions_per_record"] == 100
    assert public["retention"]["version_retention_days"] == 180
    assert public["retention"]["tombstone_retention_days"] == 90
    assert public["retention"]["mutation_retention_days"] == 180
    assert public["retention"]["change_log_retention_days"] == 30
    assert public["retention"]["backup_keep"] == 14
    assert public["retention"]["maintenance_interval_hours"] == 24
    assert public["server"]["tls_enabled"] is False
    assert public["server"]["port"] == 8654
    assert public["server"]["apps_port"] == 8655
    assert public["server"]["apps_public_url"] is None
    assert public["ai"] == {
        "tls_verify": False,
        "ca_file": None,
        "ssl_verify_enabled": False,
    }
    assert public["branding"] == {"name": "DataRoost", "description": "本地数据中枢"}
    assert "password" not in str(public).lower()


def test_apps_port_and_ai_tls_config():
    config = parse_config_data(
        {
            "server": {
                "port": 9000,
                "apps_port": 9100,
                "apps_public_url": "https://apps.example.test:9100/",
            },
            "ai": {"tls_verify": True, "ca_file": "/etc/ssl/private-ca.pem"},
        }
    )
    assert config.server.effective_apps_port == 9100
    assert config.server.apps_public_url == "https://apps.example.test:9100"
    assert config.ai.tls_verify is True
    assert config.ai.ca_file == "/etc/ssl/private-ca.pem"
    assert config.ai.ssl_verify_enabled is True

    # ca_file alone enables certificate verification with that CA bundle.
    ca_only = parse_config_data({"ai": {"ca_file": "~/ca.pem"}})
    assert ca_only.ai.tls_verify is False
    assert ca_only.ai.ssl_verify_enabled is True


def test_example_config_is_valid():
    repo_root = Path(__file__).resolve().parents[1]
    config = load_config(repo_root / "config.example.toml")
    assert config.config_file_exists
    assert config.branding.name == "DataRoost"
    assert config.branding.description == "本地数据中枢"
    assert config.server.port == 8654
    assert config.server.effective_apps_port == 8655
    assert config.ai.tls_verify is False
    assert config.ai.ca_file is None
