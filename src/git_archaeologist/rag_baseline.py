"""Empirical BM25 chunked RAG baseline for side-by-side RAG vs. 4M-token SubQ Savant comparison.

Demonstrates concretely why top-k chunk retrieval structurally fails on whole-repo + git-history
forensics: it sees only a tiny fraction of files/commits and frequently misses the exact origin
or breaking commits required to connect a cross-temporal invariant violation.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .models import ForensicFinding, PackedCorpus
from .packer import estimate_tokens

TOKEN_RE = re.compile(r"[A-Za-z0-9_]{2,}")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    kind: str  # "file" | "commit"
    source_id: str  # file path or short commit SHA
    text: str
    est_tokens: int


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text)]


def build_rag_chunks(corpus: PackedCorpus, chunk_chars: int = 2400) -> list[Chunk]:
    """Slice the packed repository XML into fixed-size chunks simulating standard RAG ingestion."""
    chunks: list[Chunk] = []
    # Parse <file ...> and <commit ...> blocks directly from corpus.prefix_text
    file_pattern = re.compile(r'<file path="([^"]+)"[^>]*>\n(.*?)\n</file>', re.DOTALL)
    commit_pattern = re.compile(r'<commit sha="([^"]+)"[^>]*>\n(.*?)\n</commit>', re.DOTALL)

    for m in file_pattern.finditer(corpus.prefix_text):
        path, body = m.group(1), m.group(2)
        for i in range(0, max(1, len(body)), chunk_chars):
            piece = body[i : i + chunk_chars]
            chunks.append(
                Chunk(
                    chunk_id=f"file:{path}#{i // chunk_chars}",
                    kind="file",
                    source_id=path,
                    text=f"{path}\n{piece}",
                    est_tokens=estimate_tokens(piece),
                )
            )

    for m in commit_pattern.finditer(corpus.prefix_text):
        sha, body = m.group(1), m.group(2)
        for i in range(0, max(1, len(body)), chunk_chars):
            piece = body[i : i + chunk_chars]
            chunks.append(
                Chunk(
                    chunk_id=f"commit:{sha}#{i // chunk_chars}",
                    kind="commit",
                    source_id=sha,
                    text=f"commit {sha}\n{piece}",
                    est_tokens=estimate_tokens(piece),
                )
            )
    return chunks


def bm25_retrieve(
    chunks: list[Chunk],
    query: str,
    *,
    top_k: int = 16,
    max_context_tokens: int = 24_000,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[Chunk]:
    """Retrieve top-k chunks using Okapi BM25 within a standard RAG token budget."""
    if not chunks:
        return []
    q_terms = _tokenize(query)
    if not q_terms:
        return chunks[:top_k]

    doc_tokens = [_tokenize(c.text) for c in chunks]
    doc_freqs: Counter[str] = Counter()
    for toks in doc_tokens:
        for term in set(toks):
            doc_freqs[term] += 1

    n_docs = len(chunks)
    avgdl = sum(len(t) for t in doc_tokens) / max(1, n_docs)
    scores: list[tuple[float, int]] = []

    for idx, toks in enumerate(doc_tokens):
        tf = Counter(toks)
        dl = len(toks)
        score = 0.0
        for term in q_terms:
            df = doc_freqs.get(term, 0)
            if df == 0:
                continue
            idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
            freq = tf.get(term, 0)
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))
        scores.append((score, idx))

    scores.sort(key=lambda x: x[0], reverse=True)
    selected: list[Chunk] = []
    used_tokens = 0
    for _, idx in scores[:top_k]:
        ch = chunks[idx]
        if used_tokens + ch.est_tokens > max_context_tokens and selected:
            break
        selected.append(ch)
        used_tokens += ch.est_tokens
    return selected


def evaluate_rag_blindspots(
    corpus: PackedCorpus,
    query: str,
    findings: list[ForensicFinding],
    *,
    top_k: int = 16,
    max_context_tokens: int = 24_000,
) -> dict[str, Any]:
    """Compare what standard BM25 RAG retrieves vs. what SubQ Savant saw in 1 pass."""
    all_chunks = build_rag_chunks(corpus)
    retrieved = bm25_retrieve(all_chunks, query, top_k=top_k, max_context_tokens=max_context_tokens)

    retrieved_files = {c.source_id for c in retrieved if c.kind == "file"}
    retrieved_commits = {c.source_id for c in retrieved if c.kind == "commit"}
    rag_tokens = sum(c.est_tokens for c in retrieved)

    total_files = max(1, len(corpus.included_files))
    total_commits = max(1, len(corpus.included_commits))

    finding_coverage: list[dict[str, Any]] = []
    fully_recoverable_by_rag = 0

    for f in findings:
        has_origin = bool(f.origin_commit) and any(
            f.origin_commit.startswith(rc) or rc.startswith(f.origin_commit)
            for rc in retrieved_commits
        )
        has_breaking = bool(f.breaking_commit) and any(
            f.breaking_commit.startswith(rc) or rc.startswith(f.breaking_commit)
            for rc in retrieved_commits
        )
        matched_files = [p for p in f.affected_files if p in retrieved_files]
        all_files_seen = len(matched_files) == len(f.affected_files) and len(f.affected_files) > 0
        # To catch a cross-temporal bug, RAG needs origin + breaking commit + affected files
        recoverable = has_origin and has_breaking and all_files_seen
        if recoverable:
            fully_recoverable_by_rag += 1
        finding_coverage.append(
            {
                "finding_id": f.id,
                "title": f.title,
                "origin_commit_retrieved": has_origin,
                "breaking_commit_retrieved": has_breaking,
                "affected_files_retrieved": f"{len(matched_files)}/{len(f.affected_files)}",
                "recoverable_by_rag": recoverable,
            }
        )

    return {
        "rag_config": {
            "retriever": "Okapi BM25",
            "top_k": top_k,
            "max_context_tokens": max_context_tokens,
            "total_chunks_indexed": len(all_chunks),
            "chunks_retrieved": len(retrieved),
        },
        "rag_visibility": {
            "tokens_seen": rag_tokens,
            "files_seen": len(retrieved_files),
            "files_total": len(corpus.included_files),
            "file_coverage_pct": round(100.0 * len(retrieved_files) / total_files, 1),
            "commits_seen": len(retrieved_commits),
            "commits_total": len(corpus.included_commits),
            "commit_coverage_pct": round(100.0 * len(retrieved_commits) / total_commits, 1),
        },
        "savant_visibility": {
            "tokens_seen": corpus.total_est_tokens,
            "files_seen": len(corpus.included_files),
            "files_total": len(corpus.included_files),
            "file_coverage_pct": 100.0,
            "commits_seen": len(corpus.included_commits),
            "commits_total": len(corpus.included_commits),
            "commit_coverage_pct": 100.0,
        },
        "findings_total": len(findings),
        "findings_recoverable_by_rag": fully_recoverable_by_rag,
        "findings_missed_by_rag": len(findings) - fully_recoverable_by_rag,
        "per_finding": finding_coverage,
    }
