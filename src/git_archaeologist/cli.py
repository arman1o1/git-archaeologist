"""Command-line interface for git-archaeologist."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .client import DEFAULT_BASE_URL, DEFAULT_MODEL, SubQSavantClient, parse_findings
from .models import ArchaeologyReport
from .packer import (
    DEFAULT_MAX_COMMITS,
    DEFAULT_TOKEN_BUDGET,
    get_working_diff,
    pack_repository,
)
from .prompts import build_audit_task, build_blast_task, build_why_task
from .rag_baseline import evaluate_rag_blindspots
from .report import write_html_report
from .server import serve_interactive_ui


def _add_common_pack_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("repo", nargs="?", default=".", help="Path to local git repository (default: .)")
    p.add_argument(
        "--budget",
        type=int,
        default=DEFAULT_TOKEN_BUDGET,
        help=f"Max token budget for packed repo + history (default: {DEFAULT_TOKEN_BUDGET:,})",
    )
    p.add_argument(
        "--max-commits",
        type=int,
        default=DEFAULT_MAX_COMMITS,
        help=f"Max git commits to include chronologically (default: {DEFAULT_MAX_COMMITS})",
    )
    p.add_argument(
        "--include",
        action="append",
        default=None,
        help="Optional path prefix filter (repeatable, e.g., --include src/ --include tests/)",
    )


def _add_savant_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"SubQ model ID (default: {DEFAULT_MODEL})")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"SubQ API base URL (default: {DEFAULT_BASE_URL})")
    p.add_argument(
        "--reasoning",
        choices=["low", "medium", "high", "max"],
        default="high",
        help="Savant reasoning_effort level (default: medium)",
    )
    p.add_argument("--mock", action="store_true", help="Run offline mock forensics without calling SubQ API")
    p.add_argument("--json-out", type=str, default=None, help="Write structured JSON report to this path")
    p.add_argument(
        "--html-out",
        type=str,
        default="archaeology_report.html",
        help="Write interactive HTML dashboard to this path (default: archaeology_report.html)",
    )


def _print_report_summary(report: ArchaeologyReport, html_path: Path | None) -> None:
    repo = report.repo_summary
    u = report.usage
    print("=" * 72)
    print(f"git-archaeologist ({report.mode.upper()}) · {repo['repo_name']} @ {repo['head_sha'][:10]}")
    print(
        f"Corpus: {repo['included_files_count']} files + {repo['included_commits_count']} commits "
        f"(~{repo['total_est_tokens']:,} tokens) | x-session-id: {repo['session_id']}"
    )
    if u:
        print(
            f"Savant: {u.prompt_tokens:,} prompt tok ({u.cached_tokens:,} cached, {u.cache_hit_rate * 100:.1f}% hit) | "
            f"{u.reasoning_tokens:,} reasoning tok | ${u.estimated_cost_usd:.4f} "
            f"({u.savings_multiplier:.1f}x cheaper than dense) | {u.latency_seconds:.1f}s"
        )
    print("=" * 72)
    print(report.executive_summary)
    print()
    for f in report.findings:
        print(f"[{f.severity.upper()}] {f.id} ({f.category}): {f.title}")
        print(f"  Commits: {f.origin_commit} -> {f.breaking_commit} | Files: {', '.join(f.affected_files)}")
        print(f"  Why RAG misses it: {f.why_rag_misses_this}")
        print(f"  Fix: {f.recommended_fix}\n")
    if report.rag_comparison:
        rc = report.rag_comparison
        rv = rc["rag_visibility"]
        print(
            f"RAG vs. Savant Proof: BM25 RAG saw {rv['file_coverage_pct']}% of files and "
            f"{rv['commit_coverage_pct']}% of git history -> missed {rc['findings_missed_by_rag']}/"
            f"{rc['findings_total']} findings."
        )
    if html_path:
        print(f"Interactive HTML dashboard written to: {html_path}")


def _execute_forensic_mode(
    args: argparse.Namespace,
    mode: str,
    query_label: str,
    task_prompt: str,
) -> int:
    corpus = pack_repository(
        args.repo,
        token_budget=args.budget,
        max_commits=args.max_commits,
        include_paths=args.include,
    )
    client = SubQSavantClient(base_url=args.base_url, model=args.model)
    parsed, reasoning, usage = client.analyze(
        corpus,
        task_prompt,
        reasoning_effort=args.reasoning,
        mock=args.mock,
    )
    findings = parse_findings(parsed)
    rag_comp = evaluate_rag_blindspots(corpus, query_label, findings)

    report = ArchaeologyReport(
        mode=mode,
        query=query_label,
        repo_summary=corpus.summary_dict(),
        executive_summary=str(parsed.get("executive_summary", "")),
        findings=findings,
        timeline_events=list(parsed.get("timeline_events") or []),
        reasoning_trace=reasoning,
        usage=usage,
        rag_comparison=rag_comp,
    )

    html_path = write_html_report(report, args.html_out) if args.html_out else None
    if args.json_out:
        out = Path(args.json_out).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")

    _print_report_summary(report, html_path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="git-archaeologist",
        description="4M-token whole-repository + deep git-history forensics powered by SubQ Savant 1.4.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # pack
    p_pack = sub.add_parser("pack", help="Pack a repo + git history and print token & cache-key stats")
    _add_common_pack_args(p_pack)
    p_pack.add_argument("--out", type=str, default=None, help="Optionally write packed XML prefix to a file")

    # audit
    p_audit = sub.add_parser("audit", help="Whole-repo + git-history forensic audit (ghost invariants & missing guards)")
    _add_common_pack_args(p_audit)
    _add_savant_args(p_audit)
    p_audit.add_argument("--focus", type=str, default=None, help="Optional focus area (e.g., auth, concurrency, caching)")
    p_audit.add_argument("--max-findings", type=int, default=8, help="Max findings to request (default: 8)")

    # why
    p_why = sub.add_parser("why", help="Trace the complete archaeological lineage of a file, line, or symbol")
    _add_common_pack_args(p_why)
    _add_savant_args(p_why)
    p_why.add_argument("target", help="File path, symbol, or line range to trace (e.g., src/auth.py:42)")

    # blast
    p_blast = sub.add_parser("blast", help="Simulate historical blast radius of a proposed diff against full repo history")
    _add_common_pack_args(p_blast)
    _add_savant_args(p_blast)
    p_blast.add_argument("--ref", type=str, default=None, help="Git ref to diff against (e.g., HEAD~1, main)")
    p_blast.add_argument("--diff-file", type=str, default=None, help="Read proposed unified diff from a file")

    # serve
    p_serve = sub.add_parser("serve", help="Launch local web UI for interactive prefix-cached 4M-token queries")
    _add_common_pack_args(p_serve)
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--model", default=DEFAULT_MODEL)
    p_serve.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p_serve.add_argument("--mock", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "pack":
        corpus = pack_repository(
            args.repo,
            token_budget=args.budget,
            max_commits=args.max_commits,
            include_paths=args.include,
        )
        print(json.dumps(corpus.summary_dict(), indent=2))
        if args.out:
            Path(args.out).write_text(corpus.prefix_text, encoding="utf-8")
            print(f"Wrote packed prefix to {args.out}")
        return 0

    if args.command == "audit":
        task = build_audit_task(focus=args.focus, max_findings=args.max_findings)
        query_label = args.focus or "ghost invariants missing guards regressions"
        return _execute_forensic_mode(args, "audit", query_label, task)

    if args.command == "why":
        task = build_why_task(args.target)
        return _execute_forensic_mode(args, "why", args.target, task)

    if args.command == "blast":
        if args.diff_file:
            diff_text = Path(args.diff_file).read_text(encoding="utf-8", errors="replace")
        else:
            diff_text = get_working_diff(args.repo, ref=args.ref)
        if not diff_text.strip():
            print("No diff found to analyze.", file=sys.stderr)
            return 1
        task = build_blast_task(diff_text)
        return _execute_forensic_mode(args, "blast", diff_text[:300], task)

    if args.command == "serve":
        corpus = pack_repository(
            args.repo,
            token_budget=args.budget,
            max_commits=args.max_commits,
            include_paths=args.include,
        )
        client = SubQSavantClient(base_url=args.base_url, model=args.model)
        serve_interactive_ui(corpus, client, host=args.host, port=args.port, mock=args.mock)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
