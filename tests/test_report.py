"""Tests for interactive HTML Forensics Dashboard and SVG lineage rendering."""

from __future__ import annotations

from pathlib import Path

from git_archaeologist.client import SubQSavantClient, parse_findings
from git_archaeologist.models import ArchaeologyReport
from git_archaeologist.packer import pack_repository
from git_archaeologist.prompts import build_audit_task
from git_archaeologist.rag_baseline import evaluate_rag_blindspots
from git_archaeologist.report import write_html_report
from tests.test_packer import _init_sample_repo


def test_write_html_report_creates_self_contained_dashboard(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    corpus = pack_repository(repo)
    client = SubQSavantClient()
    parsed, reasoning, usage = client.analyze(corpus, build_audit_task(), mock=True)
    findings = parse_findings(parsed)
    rag = evaluate_rag_blindspots(corpus, "audit", findings)

    report = ArchaeologyReport(
        mode="audit",
        query="audit",
        repo_summary=corpus.summary_dict(),
        executive_summary=parsed["executive_summary"],
        findings=findings,
        timeline_events=parsed["timeline_events"],
        reasoning_trace=reasoning,
        usage=usage,
        rag_comparison=rag,
    )

    out_html = tmp_path / "dashboard.html"
    written = write_html_report(report, out_html)
    assert written.exists()
    content = written.read_text(encoding="utf-8")
    assert "SubQ Savant 1.4" in content
    assert "<svg" in content
    assert "Standard BM25 RAG vs. SubQ Savant 4M Single-Pass" in content
    assert "filterFindings" in content
