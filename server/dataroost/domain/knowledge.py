"""In-memory platform documentation retrieval for the AI assistant.

The knowledge base is built from the documentation shipped alongside the
application (repository docs or release-package markdown files).  It uses a
small pure-stdlib BM25 implementation over CJK bigrams and ASCII tokens, so no
database schema, external service, or third-party package is required.
"""

from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import bad_request

logger = logging.getLogger("dataroost.knowledge")

MAX_QUERY_CHARS = 500
DEFAULT_LIMIT = 5
MAX_LIMIT = 8
_MAX_CHUNK_CHARS = 1000

# (source label, display title, candidate relative paths)
_DOCUMENTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("README", "README", ("README.md",)),
    ("RUNBOOK", "RUNBOOK", ("docs/runbook.md", "RUNBOOK.md")),
    ("PROTOCOL", "PROTOCOL", ("docs/protocol.md", "PROTOCOL.md")),
    (
        "ARCHITECTURE",
        "ARCHITECTURE",
        ("docs/architecture.md", "ARCHITECTURE.md"),
    ),
    ("DEPLOYMENT", "DEPLOYMENT", ("docs/deployment.md", "DEPLOYMENT.md")),
    (
        "INTEGRATION_HTML",
        "INTEGRATION_HTML",
        ("docs/integration-html.md", "INTEGRATION_HTML.md"),
    ),
    (
        "INTEGRATION_EXTENSION",
        "INTEGRATION_EXTENSION",
        ("docs/integration-extension.md", "INTEGRATION_EXTENSION.md"),
    ),
    (
        "AI_CAPABILITIES",
        "AI_CAPABILITIES",
        ("docs/ai-capabilities.md", "AI_CAPABILITIES.md"),
    ),
    ("DEVELOPMENT", "DEVELOPMENT", ("docs/development.md", "DEVELOPMENT.md")),
    ("CONFIG_EXAMPLE", "config.example.toml", ("config.example.toml",)),
)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


@dataclass(frozen=True)
class _DocumentFile:
    source: str
    title: str
    path: Path
    markdown: bool


@dataclass(frozen=True)
class _KnowledgeChunk:
    source: str
    section: str
    content: str
    tokens: Counter[str]
    length: int


@dataclass(frozen=True)
class _KnowledgeIndex:
    chunks: tuple[_KnowledgeChunk, ...]
    postings: dict[str, list[tuple[int, int]]]
    doc_freq: dict[str, int]
    avg_length: float


_INDEX_CACHE: tuple[tuple[tuple[str, int, int], ...], _KnowledgeIndex] | None = None


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _tokenize(text: str) -> Counter[str]:
    """Tokenize mixed Chinese/English docs with CJK bigrams and ASCII tokens."""
    normalized = _normalize_text(text)
    counts: Counter[str] = Counter()
    for match in _ASCII_TOKEN_RE.finditer(normalized):
        token = match.group(0)
        if len(token) >= 2 or token.isdigit():
            counts[token] += 1
    for match in _CJK_RUN_RE.finditer(normalized):
        run = match.group(0)
        if len(run) == 1:
            counts[run] += 1
            continue
        for index in range(len(run) - 1):
            counts[run[index : index + 2]] += 1
    return counts


def _candidate_roots(base_dir: Path | None = None) -> list[Path]:
    if base_dir is not None:
        return [Path(base_dir).resolve()]
    package_dir = Path(__file__).resolve().parent.parent
    roots: list[Path] = []
    if package_dir.parent.name == "server":
        roots.append(package_dir.parent.parent)
    roots.append(package_dir.parent)
    try:
        cwd = Path.cwd().resolve()
    except OSError:  # pragma: no cover - defensive
        cwd = Path.cwd()
    if cwd not in roots:
        roots.append(cwd)
    return _dedupe_paths(roots)


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    result: list[Path] = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            result.append(path)
    return result


def _discover_documents(base_dir: Path | None = None) -> list[_DocumentFile]:
    for root in _candidate_roots(base_dir):
        if not root.is_dir():
            continue
        discovered: list[_DocumentFile] = []
        for source, title, candidates in _DOCUMENTS:
            for relative in candidates:
                path = root / relative
                try:
                    resolved = path.resolve(strict=True)
                    resolved.relative_to(root)
                except (OSError, ValueError):
                    continue
                if not resolved.is_file():
                    continue
                discovered.append(
                    _DocumentFile(
                        source=source,
                        title=title,
                        path=resolved,
                        markdown=resolved.suffix.lower() in (".md", ".markdown"),
                    )
                )
                break
        if discovered:
            return discovered
    return []


def _split_long_text(text: str, limit: int = _MAX_CHUNK_CHARS) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.splitlines():
        addition = len(line) + 1
        if current and size + addition > limit:
            chunks.append("\n".join(current).strip())
            current = []
            size = 0
        if len(line) > limit:
            if current:
                chunks.append("\n".join(current).strip())
                current = []
                size = 0
            for start in range(0, len(line), limit):
                chunks.append(line[start : start + limit].strip())
            continue
        current.append(line)
        size += addition
    if current:
        chunks.append("\n".join(current).strip())
    return [chunk for chunk in chunks if chunk]


def _extract_markdown_sections(text: str, default_section: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    body_lines: list[str] = []
    fence: str | None = None

    def flush() -> None:
        body = "\n".join(body_lines).strip()
        body_lines.clear()
        if not body:
            return
        section = " > ".join(title for _, title in stack) or default_section
        for chunk in _split_long_text(body):
            sections.append((section, chunk))

    for raw_line in text.splitlines():
        stripped = raw_line.lstrip()
        if fence is not None:
            body_lines.append(raw_line)
            if stripped.startswith(fence):
                fence = None
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fence = stripped[:3]
            body_lines.append(raw_line)
            continue
        match = _HEADING_RE.match(raw_line)
        if match:
            flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            continue
        body_lines.append(raw_line)
    flush()
    return sections


def _build_index(documents: list[_DocumentFile]) -> _KnowledgeIndex:
    chunks: list[_KnowledgeChunk] = []
    for document in documents:
        try:
            text = document.path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning(
                "跳过无法读取的平台文档 source=%s path=%s error=%s",
                document.source,
                document.path,
                exc,
            )
            continue
        if document.markdown:
            sections = _extract_markdown_sections(text, document.title)
        else:
            sections = [
                (document.title, chunk)
                for chunk in _split_long_text(text)
            ]
        for section, content in sections:
            weighted: Counter[str] = Counter()
            weighted.update(_tokenize(content))
            heading_tokens = _tokenize(f"{document.source} {section}")
            for token, count in heading_tokens.items():
                weighted[token] += count * 3
            length = sum(weighted.values())
            if length <= 0:
                continue
            chunks.append(
                _KnowledgeChunk(
                    source=document.source,
                    section=section,
                    content=content,
                    tokens=weighted,
                    length=length,
                )
            )
    postings: dict[str, list[tuple[int, int]]] = {}
    doc_freq: dict[str, int] = {}
    for index, chunk in enumerate(chunks):
        for term, frequency in chunk.tokens.items():
            postings.setdefault(term, []).append((index, frequency))
            doc_freq[term] = doc_freq.get(term, 0) + 1
    if not chunks:
        logger.warning("平台知识文档索引为空：未发现或无法读取随包文档")
    avg_length = (sum(chunk.length for chunk in chunks) / len(chunks)) if chunks else 0.0
    return _KnowledgeIndex(
        chunks=tuple(chunks),
        postings=postings,
        doc_freq=doc_freq,
        avg_length=avg_length,
    )


def _get_index(base_dir: Path | None = None) -> _KnowledgeIndex:
    global _INDEX_CACHE
    documents = _discover_documents(base_dir)
    signature = tuple(
        (str(document.path), document.path.stat().st_mtime_ns, document.path.stat().st_size)
        for document in documents
    )
    if _INDEX_CACHE is not None and _INDEX_CACHE[0] == signature:
        return _INDEX_CACHE[1]
    index = _build_index(documents)
    _INDEX_CACHE = (signature, index)
    return index


def search_platform_docs(
    query: Any,
    limit: Any = DEFAULT_LIMIT,
    *,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Search bundled platform documentation and return matched sections."""
    if not isinstance(query, str) or not query.strip():
        raise bad_request("query 不能为空", field="query")
    clean_query = query.strip()
    if len(clean_query) > MAX_QUERY_CHARS:
        raise bad_request(f"query 不能超过 {MAX_QUERY_CHARS} 个字符", field="query")
    if limit is None:
        clean_limit = DEFAULT_LIMIT
    elif isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise bad_request(f"limit 必须是 1-{MAX_LIMIT} 之间的整数", field="limit")
    else:
        clean_limit = limit

    index = _get_index(base_dir)
    query_tokens = _tokenize(clean_query)
    if not index.chunks or not query_tokens:
        return {
            "query": clean_query,
            "results": [],
            "count": 0,
            "note": "平台文档中未找到匹配内容，请尝试更具体的关键词。",
        }

    k1 = 1.2
    b = 0.75
    total_docs = len(index.chunks)
    scores: dict[int, float] = {}
    for term, query_frequency in query_tokens.items():
        postings = index.postings.get(term)
        if not postings:
            continue
        df = index.doc_freq.get(term, 0)
        idf = math.log(1.0 + (total_docs - df + 0.5) / (df + 0.5))
        for chunk_index, frequency in postings:
            chunk = index.chunks[chunk_index]
            length_ratio = chunk.length / index.avg_length if index.avg_length else 1.0
            denominator = frequency + k1 * (1.0 - b + b * length_ratio)
            score = idf * (frequency * (k1 + 1.0) / denominator) * query_frequency
            scores[chunk_index] = scores.get(chunk_index, 0.0) + score

    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:clean_limit]
    results = []
    for chunk_index, score in ranked:
        chunk = index.chunks[chunk_index]
        results.append(
            {
                "source": chunk.source,
                "section": chunk.section,
                "content": chunk.content,
                "score": round(score, 3),
            }
        )
    if not results:
        return {
            "query": clean_query,
            "results": [],
            "count": 0,
            "note": "平台文档中未找到匹配内容，请尝试更具体的关键词。",
        }
    return {
        "query": clean_query,
        "results": results,
        "count": len(results),
    }


def list_knowledge_sources(base_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return the loaded documentation sources (used for diagnostics/tests)."""
    index = _get_index(base_dir)
    counts: Counter[str] = Counter(chunk.source for chunk in index.chunks)
    return [{"source": source, "chunks": count} for source, count in sorted(counts.items())]
