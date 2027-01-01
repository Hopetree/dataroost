#!/usr/bin/env python3
"""Assemble a pure-text DataRoost release directory (development-time tool).

Not shipped in the release package. Stdlib only.

Steps:
1. Verify built admin + SDK static assets exist.
2. Copy the ``dataroost`` package, gate tools, config example and docs.
3. Normalize permissions (files 0644, dirs 0755, no executable bits).
4. Run the release scanner (text extensions, binary magic, AST import gate,
   frontend asset scan). Fail if any issue is found.
5. Create a reproducible ``.tar.gz`` next to the release directory.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import re
import shutil
import sys
import tarfile
from pathlib import Path

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import scan_release  # noqa: E402 - local sibling module (stdlib only)

ALLOWED_EXTENSIONS = scan_release.ALLOWED_EXTENSIONS
SKIP_NAMES = {"__pycache__", ".DS_Store", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)
RELEASE_DIR_RE = re.compile(r"^dataroost-(\d+(?:\.\d+)*)$")
RELEASE_ARCHIVE_RE = re.compile(r"^dataroost-(\d+(?:\.\d+)*)\.tar\.gz$")
KEEP_RELEASE_VERSIONS = 2


class BuildError(RuntimeError):
    pass


def read_version() -> str:
    init_py = REPO_ROOT / "server" / "dataroost" / "__init__.py"
    match = VERSION_RE.search(init_py.read_text(encoding="utf-8"))
    if not match:
        raise BuildError(f"无法从 {init_py} 读取 __version__")
    return match.group(1)


def copy_text_tree(source: Path, destination: Path) -> int:
    """Copy regular files with whitelisted text extensions; count copied files."""
    count = 0
    for current_root, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_NAMES and not d.startswith("."))
        rel_root = Path(current_root).relative_to(source)
        target_root = destination / rel_root
        target_root.mkdir(parents=True, exist_ok=True)
        for filename in sorted(files):
            if filename in SKIP_NAMES or filename.startswith("."):
                continue
            source_file = Path(current_root) / filename
            suffix = source_file.suffix.lower()
            if suffix not in ALLOWED_EXTENSIONS:
                raise BuildError(f"源目录包含不允许进入发布包的文件类型: {source_file}")
            shutil.copyfile(source_file, target_root / filename)
            count += 1
    return count


def normalize_permissions(root: Path) -> None:
    for current_root, _dirs, files in os.walk(root):
        os.chmod(current_root, 0o755)
        for filename in files:
            os.chmod(Path(current_root) / filename, 0o644)


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _release_version(path: Path, *, directory: bool) -> str | None:
    pattern = RELEASE_DIR_RE if directory else RELEASE_ARCHIVE_RE
    match = pattern.match(path.name)
    return match.group(1) if match else None


def prune_old_releases(
    out_dir: Path, current_version: str, keep_versions: int = KEEP_RELEASE_VERSIONS
) -> list[str]:
    """Keep the current release and the immediately preceding release only."""
    versions: set[str] = {current_version}
    entries: list[tuple[Path, str]] = []
    for path in out_dir.iterdir():
        if path.is_dir():
            version = _release_version(path, directory=True)
        elif path.is_file():
            version = _release_version(path, directory=False)
        else:
            version = None
        if version is None:
            continue
        versions.add(version)
        entries.append((path, version))

    others = sorted(
        (version for version in versions if version != current_version),
        key=_version_key,
        reverse=True,
    )
    keep = {current_version, *others[: max(keep_versions - 1, 0)]}
    removed: list[str] = []
    for path, version in sorted(entries, key=lambda item: item[0].name):
        if version in keep:
            continue
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        removed.append(path.name)
    return removed


def make_archive(release_dir: Path, archive_path: Path) -> None:
    """Create a plain-text tar.gz with deterministic metadata."""
    base_name = release_dir.name
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
        entries = [release_dir, *sorted(release_dir.rglob("*"))]
        for entry in entries:
            rel = entry.relative_to(release_dir)
            arcname = base_name if rel == Path(".") else f"{base_name}/{rel.as_posix()}"
            info = tar.gettarinfo(str(entry), arcname=arcname)
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            info.mtime = 0
            if entry.is_dir():
                info.mode = 0o755
                tar.addfile(info)
            else:
                info.mode = 0o644
                with entry.open("rb") as handle:
                    tar.addfile(info, handle)
    with archive_path.open("wb") as raw_out:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_out, mtime=0) as gz:
            gz.write(buffer.getvalue())


def build_release(out_dir: Path) -> tuple[Path, Path]:
    version = read_version()
    package_source = REPO_ROOT / "server" / "dataroost"
    static_requirements = [
        package_source / "web" / "admin" / "index.html",
        package_source / "web" / "sdk" / "dataroost-sync.esm.js",
        package_source / "web" / "sdk" / "dataroost-sync.iife.js",
    ]
    missing = [str(path.relative_to(REPO_ROOT)) for path in static_requirements if not path.is_file()]
    if missing:
        raise BuildError(
            "缺少前端/SDK 构建产物，请先运行 scripts/build_frontend.sh：\n  " + "\n  ".join(missing)
        )

    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    release_dir = out_dir / f"dataroost-{version}"
    if release_dir.exists():
        shutil.rmtree(release_dir)
    release_dir.mkdir(parents=True)

    copied = 0
    copied += copy_text_tree(package_source, release_dir / "dataroost")

    tools_target = release_dir / "tools"
    tools_target.mkdir(parents=True)
    for name in ("runtime_gate.py", "scan_release.py"):
        shutil.copyfile(TOOLS_DIR / name, tools_target / name)
        copied += 1

    deploy_systemd_target = release_dir / "deploy" / "systemd"
    deploy_systemd_target.mkdir(parents=True)
    copied += copy_text_tree(REPO_ROOT / "deploy" / "systemd", deploy_systemd_target)

    single_files = [
        (REPO_ROOT / "config.example.toml", release_dir / "config.example.toml"),
        (REPO_ROOT / "README.md", release_dir / "README.md"),
        (REPO_ROOT / "CHANGELOG.md", release_dir / "CHANGELOG.md"),
        (REPO_ROOT / "docs" / "runbook.md", release_dir / "RUNBOOK.md"),
        (REPO_ROOT / "docs" / "deployment.md", release_dir / "DEPLOYMENT.md"),
        (REPO_ROOT / "docs" / "ai-capabilities.md", release_dir / "AI_CAPABILITIES.md"),
        (REPO_ROOT / "docs" / "protocol.md", release_dir / "PROTOCOL.md"),
        (REPO_ROOT / "docs" / "architecture.md", release_dir / "ARCHITECTURE.md"),
        (REPO_ROOT / "docs" / "development.md", release_dir / "DEVELOPMENT.md"),
        (REPO_ROOT / "docs" / "integration-extension.md", release_dir / "INTEGRATION_EXTENSION.md"),
        (REPO_ROOT / "docs" / "integration-html.md", release_dir / "INTEGRATION_HTML.md"),
        (REPO_ROOT / "LICENSE", release_dir / "LICENSE.txt"),
    ]
    for source, target in single_files:
        if not source.is_file():
            raise BuildError(f"缺少发布所需文件: {source}")
        shutil.copyfile(source, target)
        copied += 1

    # Pre-flight check before scanning: required runtime entry points exist.
    required = [
        "dataroost/__init__.py",
        "dataroost/__main__.py",
        "dataroost/web/admin/index.html",
        "dataroost/web/sdk/dataroost-sync.esm.js",
        "dataroost/web/sdk/dataroost-sync.iife.js",
        "tools/runtime_gate.py",
        "tools/scan_release.py",
        "deploy/systemd/dataroost.service",
        "deploy/systemd/config.example.toml",
        "config.example.toml",
        "RUNBOOK.md",
        "DEPLOYMENT.md",
        "AI_CAPABILITIES.md",
        "README.md",
        "LICENSE.txt",
        "PROTOCOL.md",
        "ARCHITECTURE.md",
        "DEVELOPMENT.md",
        "INTEGRATION_EXTENSION.md",
        "INTEGRATION_HTML.md",
    ]
    for relative in required:
        if not (release_dir / relative).is_file():
            raise BuildError(f"发布目录缺少必要文件: {relative}")

    normalize_permissions(release_dir)

    issues = scan_release.scan_release(release_dir)
    if issues:
        details = "\n".join(f"  - {issue}" for issue in issues[:60])
        raise BuildError(f"发布目录扫描未通过（{len(issues)} 个问题）:\n{details}")

    archive_path = out_dir / f"dataroost-{version}.tar.gz"
    if archive_path.exists():
        archive_path.unlink()
    make_archive(release_dir, archive_path)

    # Verify the archive unpacks to the exact same tree and still passes the scan.
    verify_dir = out_dir / f".verify-{version}"
    if verify_dir.exists():
        shutil.rmtree(verify_dir)
    verify_dir.mkdir()
    try:
        with tarfile.open(archive_path, "r:gz") as tar:
            tar.extractall(verify_dir, filter="data")
        extracted = verify_dir / f"dataroost-{version}"
        archive_issues = scan_release.scan_release(extracted)
        if archive_issues:
            raise BuildError(
                "归档解包后扫描未通过:\n" + "\n".join(f"  - {issue}" for issue in archive_issues[:30])
            )
    finally:
        shutil.rmtree(verify_dir, ignore_errors=True)

    digest = hashlib.sha256()
    with archive_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    checksum_path = out_dir / "SHA256SUMS"
    checksum_path.write_text(
        f"{digest.hexdigest()}  {archive_path.name}\n", encoding="utf-8"
    )

    removed = prune_old_releases(out_dir, version)
    if removed:
        print(f"历史版本清理: 移除 {len(removed)} 项（保留当前与上一个版本）")
    print(f"发布目录: {release_dir} ({copied} 个文件)")
    print(f"发布归档: {archive_path} ({archive_path.stat().st_size} 字节)")
    print(f"发布校验和: {checksum_path} ({digest.hexdigest()})")
    print("发布目录扫描: 通过")
    print("下一步（在目标机器上）:")
    print("  sha256sum -c SHA256SUMS")
    print(f"  tar -xzf {archive_path.name}")
    print(f"  cd dataroost-{version}")
    print("  python3.12 -B tools/runtime_gate.py --root . --report runtime-gate-report.txt")
    print("  python3.12 -B -m dataroost init && python3.12 -B -m dataroost check")
    return release_dir, archive_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="组装 DataRoost 纯文本发布目录并扫描")
    parser.add_argument("--out", default=str(REPO_ROOT / "dist"), help="输出目录（默认仓库 dist/）")
    args = parser.parse_args(argv)
    try:
        build_release(Path(args.out))
    except BuildError as exc:
        print(f"构建发布包失败: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
