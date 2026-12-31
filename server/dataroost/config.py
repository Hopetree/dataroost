"""Configuration loading and validation.

Configuration is read from a TOML file (``tomllib`` is standard library) and
validated eagerly.  Unknown keys are rejected so that typos in a hand-written
configuration file fail loudly instead of being silently ignored.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

APP_NAME = "dataroost"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8654
DEFAULT_BRAND_NAME = "DataRoost"
DEFAULT_BRAND_DESCRIPTION = "本地数据中枢"
BRAND_NAME_MAX_LENGTH = 32
BRAND_DESCRIPTION_MAX_LENGTH = 80


class ConfigError(ValueError):
    """Raised when a configuration file is missing, malformed or invalid."""


def default_config_path() -> Path:
    """Return ``$XDG_CONFIG_HOME/dataroost/config.toml`` (or ``~/.config/...``)."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / APP_NAME / "config.toml"


def default_data_dir() -> Path:
    """Return ``$XDG_DATA_HOME/dataroost`` (or ``~/.local/share/dataroost``)."""
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / APP_NAME


@dataclass(frozen=True)
class ServerConfig:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    # Hosted apps are served from a separate origin (port) so their JS never
    # shares origin capabilities with the admin console. ``None`` means
    # ``port + 1`` so overriding only ``--port`` keeps the two ports adjacent.
    apps_port: int | None = None
    apps_public_url: str | None = None
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    cors_allowed_origins: tuple[str, ...] = ()
    tls_certfile: str | None = None
    tls_keyfile: str | None = None

    @property
    def tls_enabled(self) -> bool:
        return bool(self.tls_certfile and self.tls_keyfile)

    @property
    def effective_apps_port(self) -> int:
        return self.apps_port if self.apps_port is not None else self.port + 1


@dataclass(frozen=True)
class AiConfig:
    # Preserve compatibility with self-signed internal model endpoints by
    # default, but allow explicit verification or a private CA bundle.
    tls_verify: bool = False
    ca_file: str | None = None

    @property
    def ssl_verify_enabled(self) -> bool:
        return bool(self.tls_verify or self.ca_file)


@dataclass(frozen=True)
class PathsConfig:
    data_dir: Path

    @property
    def database_path(self) -> Path:
        return self.data_dir / "dataroost.db"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def apps_dir(self) -> Path:
        return self.data_dir / "apps"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"


@dataclass(frozen=True)
class LimitsConfig:
    max_payload_bytes: int = 524288
    max_request_bytes: int = 4194304
    max_app_upload_bytes: int = 52428800
    max_import_bytes: int = 52428800
    max_batch_items: int = 100
    pull_page_size: int = 500
    pull_page_size_max: int = 1000
    admin_page_size: int = 50
    admin_page_size_max: int = 200
    json_max_depth: int = 64


@dataclass(frozen=True)
class RetentionConfig:
    versions_per_record: int = 100
    version_retention_days: int = 180
    tombstone_retention_days: int = 90
    mutation_retention_days: int = 180
    change_log_retention_days: int = 30
    backup_keep: int = 14
    maintenance_interval_hours: float = 24


@dataclass(frozen=True)
class AuthConfig:
    admin_session_ttl_hours: float = 24


@dataclass(frozen=True)
class BrandingConfig:
    name: str = DEFAULT_BRAND_NAME
    description: str = DEFAULT_BRAND_DESCRIPTION


@dataclass(frozen=True)
class AppConfig:
    server: ServerConfig = ServerConfig()
    paths: PathsConfig = PathsConfig(data_dir=Path("."))
    limits: LimitsConfig = LimitsConfig()
    retention: RetentionConfig = RetentionConfig()
    auth: AuthConfig = AuthConfig()
    branding: BrandingConfig = BrandingConfig()
    ai: AiConfig = AiConfig()
    config_path: Path | None = None
    config_file_exists: bool = False


def default_config(data_dir: Path | None = None) -> AppConfig:
    return AppConfig(paths=PathsConfig(data_dir=(data_dir or default_data_dir()).expanduser()))


def validate_server_ports(server: ServerConfig) -> None:
    """Validate primary/admin and hosted-apps listener ports (also after CLI overrides)."""
    if not 1 <= server.port <= 65535:
        raise ConfigError("server.port 必须在 1-65535 之间")
    apps_port = server.effective_apps_port
    if not 1 <= apps_port <= 65535:
        raise ConfigError(
            "server.apps_port 必须在 1-65535 之间（未显式配置时默认为 server.port + 1）"
        )
    if apps_port == server.port:
        raise ConfigError("server.apps_port 不能与 server.port 相同")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _expect_type(value: Any, expected: type, path: str) -> None:
    if expected is int:
        ok = _is_int(value)
    elif expected is float:
        ok = _is_number(value)
    else:
        ok = isinstance(value, expected)
    if not ok:
        expected_name = {int: "整数", float: "数字", str: "字符串", list: "数组", bool: "布尔值"}.get(
            expected, expected.__name__
        )
        raise ConfigError(f"配置项 {path} 必须是{expected_name}")


def _reject_unknown(table: dict[str, Any], allowed: set[str], prefix: str) -> None:
    for key in table:
        if key not in allowed:
            full = f"{prefix}.{key}" if prefix else key
            raise ConfigError(f"未知配置项: {full}")


def _as_table(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"配置段 [{key}] 必须是表")
    return value


def _parse_hosts(value: Any, path: str) -> tuple[str, ...]:
    _expect_type(value, list, path)
    hosts: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"配置项 {path} 的元素必须是非空字符串")
        item = item.strip()
        if any(ch.isspace() for ch in item):
            raise ConfigError(f"配置项 {path} 的元素不能包含空白字符")
        hosts.append(item)
    if not hosts:
        raise ConfigError(f"配置项 {path} 不能为空")
    return tuple(hosts)


def _parse_origins(value: Any) -> tuple[str, ...]:
    _expect_type(value, list, "server.cors_allowed_origins")
    origins: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError("配置项 server.cors_allowed_origins 的元素必须是非空字符串")
        origin = item.strip()
        if origin == "*":
            raise ConfigError("server.cors_allowed_origins 不允许通配符 \"*\"")
        if not (origin.startswith("http://") or origin.startswith("https://")):
            raise ConfigError(
                f"server.cors_allowed_origins 的元素必须是 http(s) 来源，例如 http://localhost:3000: {origin!r}"
            )
        origins.append(origin.rstrip("/"))
    return tuple(origins)


def _parse_apps_public_url(value: Any) -> str | None:
    if value is None:
        return None
    _expect_type(value, str, "server.apps_public_url")
    cleaned = value.strip().rstrip("/")
    if not cleaned:
        raise ConfigError("server.apps_public_url 不能为空字符串")
    parts = urlsplit(cleaned)
    if (
        parts.scheme not in ("http", "https")
        or not parts.netloc
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or parts.username
        or parts.password
    ):
        raise ConfigError(
            "server.apps_public_url 必须是 http(s) 来源（不含路径/查询/片段），"
            "例如 http://127.0.0.1:8655"
        )
    return cleaned


def _parse_brand_text(
    table: dict[str, Any],
    key: str,
    *,
    default: str,
    max_length: int,
) -> str:
    if key not in table:
        return default
    value = table[key]
    _expect_type(value, str, f"branding.{key}")
    cleaned = value.strip()
    if not cleaned:
        raise ConfigError(f"配置项 branding.{key} 不能为空")
    if len(cleaned) > max_length:
        raise ConfigError(f"配置项 branding.{key} 长度不能超过 {max_length} 个字符")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ConfigError(f"配置项 branding.{key} 不能包含控制字符")
    return cleaned


def parse_config_data(raw: dict[str, Any], *, base_dir: Path | None = None) -> AppConfig:
    """Validate a parsed TOML document and build an :class:`AppConfig`."""
    if not isinstance(raw, dict):
        raise ConfigError("配置文件顶层必须是表")
    _reject_unknown(raw, {"server", "paths", "limits", "retention", "auth", "branding", "ai"}, "")

    # [server]
    server_raw = _as_table(raw, "server")
    _reject_unknown(
        server_raw,
        {
            "host",
            "port",
            "apps_port",
            "apps_public_url",
            "allowed_hosts",
            "cors_allowed_origins",
            "tls_certfile",
            "tls_keyfile",
        },
        "server",
    )
    host = server_raw.get("host", DEFAULT_HOST)
    _expect_type(host, str, "server.host")
    if not host.strip() or any(ch.isspace() for ch in host):
        raise ConfigError("server.host 必须是非空且不含空白的主机名或 IP")
    port = server_raw.get("port", DEFAULT_PORT)
    _expect_type(port, int, "server.port")
    if not 1 <= port <= 65535:
        raise ConfigError("server.port 必须在 1-65535 之间")
    apps_port = server_raw.get("apps_port")
    if apps_port is not None:
        _expect_type(apps_port, int, "server.apps_port")
        if not 1 <= apps_port <= 65535:
            raise ConfigError("server.apps_port 必须在 1-65535 之间")
    apps_public_url = _parse_apps_public_url(server_raw.get("apps_public_url"))
    allowed_hosts = _parse_hosts(
        server_raw.get("allowed_hosts", [DEFAULT_HOST, "localhost"]), "server.allowed_hosts"
    )
    cors_origins = _parse_origins(server_raw.get("cors_allowed_origins", []))
    tls_certfile = server_raw.get("tls_certfile")
    tls_keyfile = server_raw.get("tls_keyfile")
    for key, value in (("tls_certfile", tls_certfile), ("tls_keyfile", tls_keyfile)):
        if value is not None:
            _expect_type(value, str, f"server.{key}")
            if not value.strip():
                raise ConfigError(f"server.{key} 不能为空字符串")
    if (tls_certfile is None) != (tls_keyfile is None):
        raise ConfigError("server.tls_certfile 与 server.tls_keyfile 必须同时配置")
    server = ServerConfig(
        host=host.strip(),
        port=port,
        apps_port=apps_port,
        apps_public_url=apps_public_url,
        allowed_hosts=allowed_hosts,
        cors_allowed_origins=cors_origins,
        tls_certfile=tls_certfile.strip() if isinstance(tls_certfile, str) else None,
        tls_keyfile=tls_keyfile.strip() if isinstance(tls_keyfile, str) else None,
    )
    validate_server_ports(server)

    # [paths]
    paths_raw = _as_table(raw, "paths")
    _reject_unknown(paths_raw, {"data_dir"}, "paths")
    data_dir_raw = paths_raw.get("data_dir")
    if data_dir_raw is None:
        data_dir = default_data_dir()
    else:
        _expect_type(data_dir_raw, str, "paths.data_dir")
        if not data_dir_raw.strip():
            raise ConfigError("paths.data_dir 不能为空字符串")
        data_dir = Path(data_dir_raw).expanduser()
        if not data_dir.is_absolute() and base_dir is not None:
            data_dir = (base_dir / data_dir).resolve()
    paths = PathsConfig(data_dir=data_dir)

    # [limits]
    limits_raw = _as_table(raw, "limits")
    _reject_unknown(limits_raw, set(LimitsConfig.__dataclass_fields__), "limits")
    limits_kwargs: dict[str, Any] = {}
    for field_name in LimitsConfig.__dataclass_fields__:
        if field_name in limits_raw:
            value = limits_raw[field_name]
            _expect_type(value, int, f"limits.{field_name}")
            if value <= 0:
                raise ConfigError(f"limits.{field_name} 必须大于 0")
            limits_kwargs[field_name] = value
    limits = LimitsConfig(**limits_kwargs)
    if limits.pull_page_size > limits.pull_page_size_max:
        raise ConfigError("limits.pull_page_size 不能大于 limits.pull_page_size_max")
    if limits.admin_page_size > limits.admin_page_size_max:
        raise ConfigError("limits.admin_page_size 不能大于 limits.admin_page_size_max")
    if limits.max_payload_bytes > limits.max_request_bytes:
        raise ConfigError("limits.max_payload_bytes 不能大于 limits.max_request_bytes")

    # [retention]
    retention_raw = _as_table(raw, "retention")
    _reject_unknown(retention_raw, set(RetentionConfig.__dataclass_fields__), "retention")
    retention_kwargs: dict[str, Any] = {}
    for field_name in RetentionConfig.__dataclass_fields__:
        if field_name in retention_raw:
            value = retention_raw[field_name]
            if field_name == "maintenance_interval_hours":
                _expect_type(value, float, f"retention.{field_name}")
                if value <= 0:
                    raise ConfigError(f"retention.{field_name} 必须大于 0")
                retention_kwargs[field_name] = float(value)
            else:
                _expect_type(value, int, f"retention.{field_name}")
                if value <= 0:
                    raise ConfigError(f"retention.{field_name} 必须大于 0")
                retention_kwargs[field_name] = value
    retention = RetentionConfig(**retention_kwargs)
    if retention.mutation_retention_days < retention.tombstone_retention_days:
        raise ConfigError(
            "retention.mutation_retention_days 不得小于 retention.tombstone_retention_days"
        )

    # [auth]
    auth_raw = _as_table(raw, "auth")
    _reject_unknown(auth_raw, {"admin_session_ttl_hours"}, "auth")
    ttl = auth_raw.get("admin_session_ttl_hours", 24)
    _expect_type(ttl, float, "auth.admin_session_ttl_hours")
    if ttl <= 0:
        raise ConfigError("auth.admin_session_ttl_hours 必须大于 0")
    auth = AuthConfig(admin_session_ttl_hours=float(ttl))

    # [branding]
    branding_raw = _as_table(raw, "branding")
    _reject_unknown(branding_raw, {"name", "description"}, "branding")
    branding = BrandingConfig(
        name=_parse_brand_text(
            branding_raw,
            "name",
            default=DEFAULT_BRAND_NAME,
            max_length=BRAND_NAME_MAX_LENGTH,
        ),
        description=_parse_brand_text(
            branding_raw,
            "description",
            default=DEFAULT_BRAND_DESCRIPTION,
            max_length=BRAND_DESCRIPTION_MAX_LENGTH,
        ),
    )

    # [ai]
    ai_raw = _as_table(raw, "ai")
    _reject_unknown(ai_raw, {"tls_verify", "ca_file"}, "ai")
    tls_verify = ai_raw.get("tls_verify", False)
    _expect_type(tls_verify, bool, "ai.tls_verify")
    ca_file = ai_raw.get("ca_file")
    if ca_file is not None:
        _expect_type(ca_file, str, "ai.ca_file")
        ca_file = ca_file.strip()
        if not ca_file:
            raise ConfigError("ai.ca_file 不能为空字符串")
    ai = AiConfig(tls_verify=tls_verify, ca_file=ca_file)

    return AppConfig(
        server=server,
        paths=paths,
        limits=limits,
        retention=retention,
        auth=auth,
        branding=branding,
        ai=ai,
    )


def load_config(path: str | os.PathLike[str] | None = None) -> AppConfig:
    """Load configuration from ``path`` (or the default location if omitted).

    A missing default configuration file is fine and falls back to defaults.
    An explicitly supplied path that does not exist raises :class:`ConfigError`.
    """
    explicit = path is not None
    config_path = Path(path).expanduser() if explicit else default_config_path()
    if not config_path.exists():
        if explicit:
            raise ConfigError(f"配置文件不存在: {config_path}")
        return default_config()
    if config_path.is_dir():
        raise ConfigError(f"配置路径是目录而不是文件: {config_path}")
    try:
        with config_path.open("rb") as fh:
            raw = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"配置文件 TOML 解析失败: {config_path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"无法读取配置文件 {config_path}: {exc}") from exc
    config = parse_config_data(raw, base_dir=config_path.parent)
    return replace(config, config_path=config_path, config_file_exists=True)


def with_overrides(config: AppConfig, *, data_dir: str | os.PathLike[str] | None = None) -> AppConfig:
    """Return a copy of ``config`` with CLI-level overrides applied."""
    if data_dir is None:
        return config
    return replace(config, paths=PathsConfig(data_dir=Path(data_dir).expanduser()))


def _redacted_public_origins(origins: tuple[str, ...]) -> list[str]:
    return list(origins)


def public_config(config: AppConfig) -> dict[str, Any]:
    """Return the read-only, non-secret configuration view for the admin API."""
    return {
        "server": {
            "host": config.server.host,
            "port": config.server.port,
            "apps_port": config.server.effective_apps_port,
            "apps_public_url": config.server.apps_public_url,
            "allowed_hosts": list(config.server.allowed_hosts),
            "cors_allowed_origins": _redacted_public_origins(config.server.cors_allowed_origins),
            "tls_enabled": config.server.tls_enabled,
        },
        "ai": {
            "tls_verify": config.ai.tls_verify,
            "ca_file": config.ai.ca_file,
            "ssl_verify_enabled": config.ai.ssl_verify_enabled,
        },
        "paths": {
            "data_dir": str(config.paths.data_dir),
            "database": str(config.paths.database_path),
            "backups_dir": str(config.paths.backups_dir),
            "apps_dir": str(config.paths.apps_dir),
            "logs_dir": str(config.paths.logs_dir),
        },
        "limits": {
            "max_payload_bytes": config.limits.max_payload_bytes,
            "max_request_bytes": config.limits.max_request_bytes,
            "max_app_upload_bytes": config.limits.max_app_upload_bytes,
            "max_import_bytes": config.limits.max_import_bytes,
            "max_batch_items": config.limits.max_batch_items,
            "pull_page_size": config.limits.pull_page_size,
            "pull_page_size_max": config.limits.pull_page_size_max,
            "admin_page_size": config.limits.admin_page_size,
            "admin_page_size_max": config.limits.admin_page_size_max,
            "json_max_depth": config.limits.json_max_depth,
        },
        "retention": {
            "versions_per_record": config.retention.versions_per_record,
            "version_retention_days": config.retention.version_retention_days,
            "tombstone_retention_days": config.retention.tombstone_retention_days,
            "mutation_retention_days": config.retention.mutation_retention_days,
            "change_log_retention_days": config.retention.change_log_retention_days,
            "backup_keep": config.retention.backup_keep,
            "maintenance_interval_hours": config.retention.maintenance_interval_hours,
        },
        "auth": {
            "admin_session_ttl_hours": config.auth.admin_session_ttl_hours,
        },
        "branding": {
            "name": config.branding.name,
            "description": config.branding.description,
        },
    }
