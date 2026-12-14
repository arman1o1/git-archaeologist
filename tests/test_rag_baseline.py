"""Tests for the Okapi BM25 RAG blindspot evaluator."""

from __future__ import annotations

from pathlib import Path

from git_archaeologist.models import ForensicFinding
from git_archaeologist.packer import pack_repository
from git_archaeologist.rag_baseline import build_rag_chunks, evaluate_rag_blindspots
from tests.test_packer import _init_sample_repo


def test_rag_blindspot_evaluator_detects_missed_commits_under_tight_topk(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    corpus = pack_repository(repo)
    chunks = build_rag_chunks(corpus)
    assert len(chunks) >= 5

    finding = ForensicFinding(
        id="GA-001",
        category="ghost_invariant",
        severity="critical",
        title="Auth bypass on export endpoint",
        summary="Export endpoint lacks token verification",
        affected_files=["src/routes.py", "src/security.py"],
        origin_commit=corpus.included_commits[0].short_sha,
        origin_date=corpus.included_commits[0].date[:10],
        breaking_commit=corpus.included_commits[-1].short_sha,
        breaking_date=corpus.included_commits[-1].date[:10],
        evidence="Origin commit added check; later commit missed it.",
        why_rag_misses_this="Top-k misses historical commit.",
        recommended_fix="Call verify_token in public_export.",
    )

    result = evaluate_rag_blindspots(corpus, "export endpoint", [finding], top_k=1, max_context_tokens=500)
    assert result["savant_visibility"]["file_coverage_pct"] == 100.0
    assert result["savant_visibility"]["commit_coverage_pct"] == 100.0
    assert result["findings_missed_by_rag"] == 1
    assert result["per_finding"][0]["recoverable_by_rag"] is False
