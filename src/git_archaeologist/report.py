"""Self-contained dark-mode interactive HTML Temporal Forensics Dashboard generator."""

from __future__ import annotations

import html
import json
from pathlib import Path

from .models import ArchaeologyReport


def _esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


def _fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def _render_svg_lineage(report: ArchaeologyReport) -> str:
    """Render a clean inline SVG connecting origin commits -> breaking commits -> affected files."""
    findings = report.findings[:6]
    if not findings:
        return (
            '<div class="empty-graph">No cross-temporal edges to plot for this run.</div>'
        )

    row_h = 68
    height = max(180, len(findings) * row_h + 64)
    width = 960
    sev_colors = {
        "critical": "#ff5c7c",
        "high": "#ff9f43",
        "medium": "#4bcffa",
        "low": "#808e9b",
    }

    lines = [
        f'<svg viewBox="0 0 {width} {height}" class="lineage-svg" role="img" aria-label="Temporal invariant lineage graph">',
        '<defs>',
        '<marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b"/>',
        '</marker>',
        '</defs>',
        '<text x="30" y="26" fill="#94a3b8" font-size="12" font-weight="600" letter-spacing="0.08em">ORIGIN COMMIT</text>',
        '<text x="330" y="26" fill="#94a3b8" font-size="12" font-weight="600" letter-spacing="0.08em">BREAKING / DRIFT COMMIT</text>',
        '<text x="640" y="26" fill="#94a3b8" font-size="12" font-weight="600" letter-spacing="0.08em">AFFECTED FILE(S) AT HEAD</text>',
    ]

    for idx, f in enumerate(findings):
        y = 58 + idx * row_h
        color = sev_colors.get(f.severity.lower(), "#4bcffa")
        origin = _esc(f.origin_commit[:10] or "origin")
        origin_dt = _esc(f.origin_date[:10])
        brk = _esc(f.breaking_commit[:10] or "HEAD")
        brk_dt = _esc(f.breaking_date[:10])
        target_file = _esc(f.affected_files[0] if f.affected_files else "repo")
        if len(target_file) > 34:
            target_file = "…" + target_file[-33:]

        lines.extend(
            [
                # Connecting curves
                f'<path d="M 220 {y + 18} C 265 {y + 18}, 275 {y + 18}, 322 {y + 18}" stroke="{color}" stroke-width="2" fill="none" stroke-opacity="0.75" marker-end="url(#arrow)"/>',
                f'<path d="M 520 {y + 18} C 565 {y + 18}, 580 {y + 18}, 632 {y + 18}" stroke="{color}" stroke-width="2" fill="none" stroke-dasharray="5 4" stroke-opacity="0.8" marker-end="url(#arrow)"/>',
                # Origin box
                f'<rect x="30" y="{y}" width="190" height="38" rx="8" fill="#111827" stroke="#334155" stroke-width="1.2"/>',
                f'<text x="44" y="{y + 16}" fill="#e2e8f0" font-family="monospace" font-size="12" font-weight="700">{origin}</text>',
                f'<text x="44" y="{y + 30}" fill="#94a3b8" font-size="10">{origin_dt} · {_esc(f.id)}</text>',
                # Breaking box
                f'<rect x="330" y="{y}" width="190" height="38" rx="8" fill="#111827" stroke="{color}" stroke-width="1.5"/>',
                f'<text x="344" y="{y + 16}" fill="{color}" font-family="monospace" font-size="12" font-weight="700">{brk}</text>',
                f'<text x="344" y="{y + 30}" fill="#94a3b8" font-size="10">{brk_dt} · {_esc(f.category)}</text>',
                # Target file box
                f'<rect x="640" y="{y}" width="290" height="38" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.2"/>',
                f'<text x="654" y="{y + 23}" fill="#38bdf8" font-family="monospace" font-size="11.5">{target_file}</text>',
            ]
        )

    lines.append("</svg>")
    return "\n".join(lines)


def render_html_report(report: ArchaeologyReport) -> str:
    """Render a standalone, zero-dependency interactive HTML forensics dashboard."""
    repo = report.repo_summary
    usage = report.usage
    rag = report.rag_comparison or {}

    prompt_tokens = usage.prompt_tokens if usage else int(repo.get("total_est_tokens", 0))
    cached_tokens = usage.cached_tokens if usage else 0
    cache_pct = round(100.0 * cached_tokens / prompt_tokens, 1) if prompt_tokens else 0.0
    cost_usd = usage.estimated_cost_usd if usage else 0.0
    savings_x = usage.savings_multiplier if usage else 0.0
    latency = usage.latency_seconds if usage else 0.0
    reasoning_tok = usage.reasoning_tokens if usage else 0
    is_mock = usage.mock if usage else False

    findings_html = []
    for f in report.findings:
        files_badges = "".join(
            f'<span class="file-chip">{_esc(p)}</span>' for p in f.affected_files
        )
        findings_html.append(
            f"""
            <article class="finding-card sev-{_esc(f.severity)}" data-sev="{_esc(f.severity)}" data-cat="{_esc(f.category)}">
              <div class="finding-head">
                <div class="badges">
                  <span class="badge sev-badge-{_esc(f.severity)}">{_esc(f.severity.upper())}</span>
                  <span class="badge cat-badge">{_esc(f.category.replace('_', ' '))}</span>
                  <span class="badge id-badge">{_esc(f.id)}</span>
                </div>
                <div class="commit-span">
                  <span class="sha">{_esc(f.origin_commit or 'origin')}</span>
                  <span class="arrow">→</span>
                  <span class="sha sha-break">{_esc(f.breaking_commit or 'HEAD')}</span>
                </div>
              </div>
              <h3>{_esc(f.title)}</h3>
              <p class="finding-summary">{_esc(f.summary)}</p>
              <div class="file-row">{files_badges}</div>
              <div class="detail-grid">
                <div class="detail-box">
                  <div class="detail-label">Cross-Temporal Evidence</div>
                  <p>{_esc(f.evidence)}</p>
                </div>
                <div class="detail-box detail-rag">
                  <div class="detail-label">Why Chunked RAG Misses This</div>
                  <p>{_esc(f.why_rag_misses_this)}</p>
                </div>
                <div class="detail-box detail-fix">
                  <div class="detail-label">Recommended Fix</div>
                  <p>{_esc(f.recommended_fix)}</p>
                </div>
              </div>
            </article>
            """
        )

    rag_section = ""
    if rag:
        rv = rag.get("rag_visibility") or {}
        sv = rag.get("savant_visibility") or {}
        rows = []
        for item in rag.get("per_finding") or []:
            ok_badge = (
                '<span class="pill-ok">RECOVERABLE</span>'
                if item.get("recoverable_by_rag")
                else '<span class="pill-miss">MISSED BY RAG</span>'
            )
            rows.append(
                f"<tr>"
                f"<td><code>{_esc(item.get('finding_id'))}</code></td>"
                f"<td>{_esc(item.get('title'))}</td>"
                f"<td>{'✓' if item.get('origin_commit_retrieved') else '✗'}</td>"
                f"<td>{'✓' if item.get('breaking_commit_retrieved') else '✗'}</td>"
                f"<td>{_esc(item.get('affected_files_retrieved'))}</td>"
                f"<td>{ok_badge}</td>"
                f"</tr>"
            )
        rag_section = f"""
        <section class="panel">
          <div class="panel-header">
            <h2>Empirical Proof: Standard BM25 RAG vs. SubQ Savant 4M Single-Pass</h2>
            <span class="tag-pill">{rag.get('findings_missed_by_rag', 0)}/{rag.get('findings_total', 0)} findings invisible to RAG</span>
          </div>
          <div class="compare-grid">
            <div class="compare-card">
              <div class="compare-title">Standard Chunked RAG (Okapi BM25, top-{rag.get('rag_config', {}).get('top_k', 16)})</div>
              <div class="meter-row">
                <span>HEAD File Coverage</span>
                <span>{rv.get('files_seen', 0)}/{rv.get('files_total', 0)} ({rv.get('file_coverage_pct', 0)}%)</span>
              </div>
              <div class="meter"><div class="meter-fill fill-rag" style="width:{rv.get('file_coverage_pct', 0)}%"></div></div>
              <div class="meter-row">
                <span>Git Commit History Coverage</span>
                <span>{rv.get('commits_seen', 0)}/{rv.get('commits_total', 0)} ({rv.get('commit_coverage_pct', 0)}%)</span>
              </div>
              <div class="meter"><div class="meter-fill fill-rag" style="width:{rv.get('commit_coverage_pct', 0)}%"></div></div>
            </div>
            <div class="compare-card compare-savant">
              <div class="compare-title">SubQ Savant 1.4 (Single-Pass 4M Context)</div>
              <div class="meter-row">
                <span>HEAD File Coverage</span>
                <span>{sv.get('files_seen', 0)}/{sv.get('files_total', 0)} (100.0%)</span>
              </div>
              <div class="meter"><div class="meter-fill fill-savant" style="width:100%"></div></div>
              <div class="meter-row">
                <span>Git Commit History Coverage</span>
                <span>{sv.get('commits_seen', 0)}/{sv.get('commits_total', 0)} (100.0%)</span>
              </div>
              <div class="meter"><div class="meter-fill fill-savant" style="width:100%"></div></div>
            </div>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Finding</th>
                  <th>Origin SHA Seen?</th>
                  <th>Breaking SHA Seen?</th>
                  <th>Files Seen</th>
                  <th>RAG Verdict</th>
                </tr>
              </thead>
              <tbody>
                {''.join(rows)}
              </tbody>
            </table>
          </div>
        </section>
        """

    timeline_items = []
    for ev in report.timeline_events:
        timeline_items.append(
            f"""
            <div class="tl-item">
              <div class="tl-dot"></div>
              <div class="tl-meta"><code>{_esc(ev.get('commit'))}</code> · {_esc(ev.get('date'))} · <span class="tl-phase">{_esc(ev.get('phase'))}</span></div>
              <div class="tl-desc">{_esc(ev.get('description'))}</div>
            </div>
            """
        )

    mock_banner = (
        '<div class="mock-banner">OFFLINE MOCK DEMO — Export <code>SUBQ_API_KEY</code> and re-run without <code>--mock</code> for live SubQ Savant 1.4 4M-token forensics.</div>'
        if is_mock
        else ""
    )

    svg_graph = _render_svg_lineage(report)
    raw_json = html.escape(json.dumps(report.to_dict(), indent=2))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>git-archaeologist · {_esc(repo.get('repo_name', 'Repository'))}</title>
<style>
  :root {{
    --bg: #070b14;
    --surface: #0e1626;
    --surface-2: #131f35;
    --border: #1e2d4a;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --accent-2: #818cf8;
    --green: #34d399;
    --crit: #ff5c7c;
    --high: #ff9f43;
    --med: #4bcffa;
    --low: #94a3b8;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: radial-gradient(circle at top right, #111c36 0%, var(--bg) 52%);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
    line-height: 1.55;
  }}
  .wrap {{ max-width: 1120px; margin: 0 auto; padding: 28px 20px 64px; }}
  .mock-banner {{
    background: rgba(255, 159, 67, 0.14);
    border: 1px solid rgba(255, 159, 67, 0.45);
    color: #ffd099;
    padding: 10px 14px;
    border-radius: 10px;
    font-size: 13px;
    margin-bottom: 18px;
  }}
  .hero {{
    background: linear-gradient(135deg, rgba(56, 189, 248, 0.10), rgba(129, 140, 248, 0.08));
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 24px 26px;
    margin-bottom: 22px;
  }}
  .hero-top {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
  }}
  .brand {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; color: var(--accent); letter-spacing: 0.06em; text-transform: uppercase; }}
  h1 {{ margin: 6px 0 8px; font-size: 28px; letter-spacing: -0.02em; }}
  .exec-summary {{ color: #cbd5e1; max-width: 880px; margin: 0; font-size: 15px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 12px;
    margin-top: 20px;
  }}
  .kpi {{
    background: rgba(7, 11, 20, 0.65);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 14px;
  }}
  .kpi-label {{ font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.07em; }}
  .kpi-val {{ font-size: 22px; font-weight: 700; margin-top: 4px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
  .kpi-sub {{ font-size: 11.5px; color: var(--muted); margin-top: 2px; }}
  .panel {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 20px 22px;
    margin-bottom: 22px;
  }}
  .panel-header {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px;
    margin-bottom: 16px;
  }}
  h2 {{ margin: 0; font-size: 18px; letter-spacing: -0.01em; }}
  .tag-pill {{
    background: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.35);
    color: var(--accent);
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
  }}
  .filters {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }}
  .filter-btn {{
    background: var(--surface-2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 6px 12px;
    font-size: 12.5px;
    cursor: pointer;
  }}
  .filter-btn.active {{ background: var(--accent); color: #04101f; border-color: var(--accent); font-weight: 600; }}
  .finding-card {{
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-left: 4px solid var(--med);
    border-radius: 12px;
    padding: 16px 18px;
    margin-bottom: 14px;
  }}
  .sev-critical {{ border-left-color: var(--crit); }}
  .sev-high {{ border-left-color: var(--high); }}
  .sev-medium {{ border-left-color: var(--med); }}
  .sev-low {{ border-left-color: var(--low); }}
  .finding-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .badge {{ font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 6px; text-transform: uppercase; letter-spacing: 0.04em; }}
  .sev-badge-critical {{ background: rgba(255,92,124,0.18); color: #ff8aa1; }}
  .sev-badge-high {{ background: rgba(255,159,67,0.18); color: #ffbe7d; }}
  .sev-badge-medium {{ background: rgba(75,207,250,0.16); color: #7ce0ff; }}
  .sev-badge-low {{ background: rgba(148,163,184,0.18); color: #cbd5e1; }}
  .cat-badge {{ background: rgba(129,140,248,0.16); color: #a5b4fc; }}
  .id-badge {{ background: rgba(15,23,42,0.8); color: var(--muted); font-family: monospace; }}
  .commit-span {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: var(--muted); }}
  .sha {{ background: #09101f; border: 1px solid var(--border); padding: 2px 7px; border-radius: 6px; color: #cbd5e1; }}
  .sha-break {{ border-color: rgba(255,92,124,0.45); color: #ff9db0; }}
  .finding-card h3 {{ margin: 4px 0 8px; font-size: 16.5px; }}
  .finding-summary {{ margin: 0 0 10px; color: #cbd5e1; font-size: 14px; }}
  .file-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }}
  .file-chip {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; background: #09101f; color: var(--accent); border: 1px solid var(--border); padding: 2px 8px; border-radius: 6px; }}
  .detail-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 10px; }}
  .detail-box {{ background: rgba(7, 11, 20, 0.55); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; font-size: 13px; }}
  .detail-box p {{ margin: 4px 0 0; color: #cbd5e1; }}
  .detail-label {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }}
  .detail-rag .detail-label {{ color: #ff9f43; }}
  .detail-fix .detail-label {{ color: var(--green); }}
  .lineage-svg {{ width: 100%; height: auto; display: block; background: rgba(7, 11, 20, 0.55); border-radius: 12px; border: 1px solid var(--border); }}
  .compare-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; margin-bottom: 16px; }}
  .compare-card {{ background: rgba(7, 11, 20, 0.55); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }}
  .compare-savant {{ border-color: rgba(52, 211, 153, 0.45); }}
  .compare-title {{ font-weight: 700; font-size: 14px; margin-bottom: 10px; }}
  .meter-row {{ display: flex; justify-content: space-between; font-size: 12.5px; color: var(--muted); margin-top: 8px; }}
  .meter {{ height: 8px; background: #1e293b; border-radius: 999px; overflow: hidden; margin-top: 5px; }}
  .meter-fill {{ height: 100%; border-radius: 999px; }}
  .fill-rag {{ background: linear-gradient(90deg, #ff5c7c, #ff9f43); }}
  .fill-savant {{ background: linear-gradient(90deg, #38bdf8, #34d399); }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.05em; }}
  .pill-miss {{ background: rgba(255,92,124,0.18); color: #ff8aa1; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; }}
  .pill-ok {{ background: rgba(52,211,153,0.16); color: #6ee7b7; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; }}
  .timeline {{ border-left: 2px solid var(--border); padding-left: 16px; margin-left: 6px; }}
  .tl-item {{ position: relative; margin-bottom: 14px; }}
  .tl-dot {{ position: absolute; left: -22px; top: 5px; width: 10px; height: 10px; border-radius: 50%; background: var(--accent); }}
  .tl-meta {{ font-size: 12px; color: var(--muted); }}
  .tl-phase {{ color: var(--accent-2); text-transform: uppercase; font-weight: 600; font-size: 11px; }}
  .tl-desc {{ font-size: 14px; margin-top: 2px; }}
  details {{ margin-top: 10px; }}
  summary {{ cursor: pointer; color: var(--accent); font-size: 13px; font-weight: 600; }}
  pre {{ background: #050810; border: 1px solid var(--border); border-radius: 10px; padding: 14px; overflow-x: auto; font-size: 12px; color: #cbd5e1; white-space: pre-wrap; }}
</style>
</head>
<body>
<div class="wrap">
  {mock_banner}
  <header class="hero">
    <div class="hero-top">
      <div class="brand">git-archaeologist · Built with SubQ Savant 1.4 (4M Context)</div>
      <span class="tag-pill">mode: {_esc(report.mode)} · session: {_esc(repo.get('session_id', ''))}</span>
    </div>
    <h1>{_esc(repo.get('repo_name', 'Repository'))} <span style="color:#64748b;font-weight:400;font-size:18px;">@{_esc(str(repo.get('head_sha', ''))[:10])}</span></h1>
    <p class="exec-summary">{_esc(report.executive_summary)}</p>
    <div class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">Single-Pass Context</div>
        <div class="kpi-val">{_fmt_tokens(prompt_tokens)} tok</div>
        <div class="kpi-sub">{repo.get('included_files_count', 0)} files + {repo.get('included_commits_count', 0)} commits</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Prefix Cache Hit</div>
        <div class="kpi-val" style="color:var(--green);">{cache_pct}%</div>
        <div class="kpi-sub">{_fmt_tokens(cached_tokens)} cached @ $0.01/1M</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Savant Cost</div>
        <div class="kpi-val">${cost_usd:.4f}</div>
        <div class="kpi-sub">{savings_x:.1f}x cheaper than dense 1M+</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Findings / Reasoning</div>
        <div class="kpi-val">{len(report.findings)}</div>
        <div class="kpi-sub">{_fmt_tokens(reasoning_tok)} reasoning tok · {latency:.1f}s</div>
      </div>
    </div>
  </header>

  <section class="panel">
    <div class="panel-header">
      <h2>Temporal Invariant Lineage Graph</h2>
      <span class="tag-pill">Origin Commit → Drift Commit → HEAD File</span>
    </div>
    {svg_graph}
  </section>

  {rag_section}

  <section class="panel">
    <div class="panel-header">
      <h2>Forensic Findings ({len(report.findings)})</h2>
    </div>
    <div class="filters">
      <button class="filter-btn active" onclick="filterFindings('all', this)">All</button>
      <button class="filter-btn" onclick="filterFindings('critical', this)">Critical</button>
      <button class="filter-btn" onclick="filterFindings('high', this)">High</button>
      <button class="filter-btn" onclick="filterFindings('medium', this)">Medium</button>
      <button class="filter-btn" onclick="filterFindings('ghost_invariant', this)">Ghost Invariant</button>
      <button class="filter-btn" onclick="filterFindings('missing_guard', this)">Missing Guard</button>
    </div>
    <div id="findings-list">
      {''.join(findings_html) or '<p style="color:#94a3b8;">No findings reported.</p>'}
    </div>
  </section>

  <section class="panel">
    <div class="panel-header">
      <h2>Architectural Evolution Timeline</h2>
    </div>
    <div class="timeline">
      {''.join(timeline_items) or '<p style="color:#94a3b8;">No timeline events recorded.</p>'}
    </div>
    <details>
      <summary>Inspect SubQ Savant Reasoning Trace</summary>
      <pre>{_esc(report.reasoning_trace or 'No reasoning trace returned.')}</pre>
    </details>
    <details>
      <summary>Inspect Raw Structured JSON Report</summary>
      <pre>{raw_json}</pre>
    </details>
  </section>
</div>
<script>
function filterFindings(key, btn) {{
  document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('.finding-card').forEach(card => {{
    if (key === 'all' || card.dataset.sev === key || card.dataset.cat === key) {{
      card.style.display = 'block';
    }} else {{
      card.style.display = 'none';
    }}
  }});
}}
</script>
</body>
</html>
"""


def write_html_report(report: ArchaeologyReport, output_path: str | Path) -> Path:
    dest = Path(output_path).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(render_html_report(report), encoding="utf-8")
    return dest
