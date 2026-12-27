from __future__ import annotations

import json
from pathlib import Path

import pytest

from dataroost.domain.errors import DomainError
from dataroost.domain.knowledge import (
    list_knowledge_sources,
    search_platform_docs,
)


def test_knowledge_sources_cover_shipped_docs():
    sources = {item["source"]: item["chunks"] for item in list_knowledge_sources()}
    expected = {
        "README",
        "RUNBOOK",
        "PROTOCOL",
        "ARCHITECTURE",
        "DEPLOYMENT",
        "INTEGRATION_HTML",
        "INTEGRATION_EXTENSION",
        "AI_CAPABILITIES",
        "DEVELOPMENT",
        "CONFIG_EXAMPLE",
    }
    assert expected <= set(sources)
    assert all(sources[name] > 0 for name in expected)


@pytest.mark.parametrize(
    "query, expected_source, needle",
    [
        ("如何配置 TLS 和局域网访问", {"RUNBOOK", "DEPLOYMENT"}, "TLS"),
        ("ZIP 上传合规要求 最大文件大小 50 MiB", {"INTEGRATION_HTML", "PROTOCOL", "README"}, "50 MiB"),
        ("数据库文件很大 空闲页 VACUUM 压缩", {"RUNBOOK"}, "VACUUM"),
        ("忘记管理员密码怎么办", {"RUNBOOK"}, "reset-password"),
        ("Token 白名单 过期 轮换", {"PROTOCOL", "ARCHITECTURE"}, "白名单"),
        ("默认保留策略 versions_per_record backup_keep", {"PROTOCOL", "CONFIG_EXAMPLE", "README"}, "versions_per_record"),
        ("单页应用如何接入同步 SDK", {"INTEGRATION_HTML", "README"}, "SDK"),
        ("浏览器扩展定时同步 chrome.alarms", {"INTEGRATION_EXTENSION", "README"}, "alarms"),
        ("集合 kv 和 doc 模式冲突矩阵", {"PROTOCOL"}, "冲突矩阵"),
        ("AI 助手有哪些工具", {"AI_CAPABILITIES"}, "工具"),
        ("修改管理员密码", {"PROTOCOL", "README", "RUNBOOK"}, "密码"),
    ],
)
def test_platform_doc_search_relevant_sections(query, expected_source, needle):
    result = search_platform_docs(query, limit=3)
    assert result["count"] >= 1
    top = result["results"][0]
    assert top["source"] in expected_source
    combined = top["section"] + "\n" + top["content"]
    assert needle.lower() in combined.lower()
    assert 0 < top["score"]
    assert len(result["results"]) <= 3
    # Results expose logical document sources, never absolute host paths.
    serialized = json.dumps(result["results"], ensure_ascii=False)
    assert "/Users/" not in serialized
    assert "/private/" not in serialized


def test_platform_doc_search_validation_and_empty_results():
    with pytest.raises(DomainError) as exc_info:
        search_platform_docs("")
    assert exc_info.value.code == "invalid_request"
    assert "query" in exc_info.value.message
    with pytest.raises(DomainError):
        search_platform_docs("   ")
    with pytest.raises(DomainError):
        search_platform_docs("x" * 501)
    with pytest.raises(DomainError):
        search_platform_docs("TLS", limit=0)
    with pytest.raises(DomainError):
        search_platform_docs("TLS", limit=9)
    with pytest.raises(DomainError):
        search_platform_docs("TLS", limit=True)

    empty = search_platform_docs("zzzzqqqqxxxxyyyy", limit=5)
    assert empty["results"] == []
    assert empty["count"] == 0
    assert "未找到" in empty["note"]


def test_platform_doc_index_chunks_sections_and_refreshes(tmp_path: Path):
    docs = tmp_path / "docs"
    docs.mkdir()
    runbook = docs / "runbook.md"
    runbook.write_text(
        "# 运维手册\n\n## 5. TLS 配置\n\n使用 `allowed_hosts` 和证书配置 TLS。\n\n"
        "## 6. 备份恢复\n\n使用 `restore --yes` 恢复备份。\n",
        encoding="utf-8",
    )
    result = search_platform_docs("如何配置 TLS 证书", base_dir=tmp_path)
    assert result["results"][0]["source"] == "RUNBOOK"
    assert "5. TLS 配置" in result["results"][0]["section"]
    assert "allowed_hosts" in result["results"][0]["content"]

    runbook.write_text(
        "# 运维手册\n\n## 7. 新增的迁移说明\n\n这里介绍 `incremental_vacuum` 的特殊说明。\n",
        encoding="utf-8",
    )
    refreshed = search_platform_docs("incremental_vacuum 特殊说明", base_dir=tmp_path)
    assert refreshed["count"] == 1
    assert refreshed["results"][0]["source"] == "RUNBOOK"
    assert "incremental_vacuum" in refreshed["results"][0]["content"]
