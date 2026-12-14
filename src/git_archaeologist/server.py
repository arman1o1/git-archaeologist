"""Zero-dependency local web UI server for interactive prefix-cached Savant 4M forensics."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

from .client import SubQSavantClient, parse_findings
from .models import ArchaeologyReport, PackedCorpus
from .prompts import build_audit_task, build_blast_task, build_why_task
from .rag_baseline import evaluate_rag_blindspots

SERVER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>git-archaeologist · Live Cached 4M Forensics</title>
<style>
  body { margin: 0; background: #070b14; color: #e2e8f0; font-family: -apple-system, BlinkMacSystemFont, Inter, sans-serif; }
  .wrap { max-width: 980px; margin: 0 auto; padding: 28px 20px; }
  h1 { margin: 0 0 6px; font-size: 24px; }
  .meta { color: #94a3b8; font-size: 13px; margin-bottom: 20px; font-family: monospace; }
  .card { background: #0e1626; border: 1px solid #1e2d4a; border-radius: 14px; padding: 18px; margin-bottom: 18px; }
  .row { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
  select, input, textarea, button {
    background: #070b14; color: #e2e8f0; border: 1px solid #1e2d4a; border-radius: 8px; padding: 10px 12px; font-size: 14px;
  }
  input, textarea { flex: 1; min-width: 240px; }
  button { background: #38bdf8; color: #04101f; font-weight: 700; cursor: pointer; border-color: #38bdf8; }
  button:disabled { opacity: 0.5; cursor: wait; }
  pre { background: #050810; border: 1px solid #1e2d4a; border-radius: 10px; padding: 14px; overflow-x: auto; font-size: 12.5px; white-space: pre-wrap; }
  .telemetry { display: flex; flex-wrap: wrap; gap: 12px; font-family: monospace; font-size: 12.5px; color: #34d399; margin-bottom: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>git-archaeologist · Live 4M-Token Forensics</h1>
  <div class="meta" id="repo-meta">Loading packed corpus metadata...</div>
  <div class="card">
    <div class="row">
      <select id="mode">
        <option value="audit">audit (Ghost Invariants & Missing Guards)</option>
        <option value="why">why (Codebase Time-Travel)</option>
        <option value="blast">blast (Historical Blast-Radius Diff)</option>
      </select>
      <select id="effort">
        <option value="low">reasoning: low (fastest)</option>
        <option value="medium" selected>reasoning: medium</option>
        <option value="high">reasoning: high (deepest)</option>
      </select>
    </div>
    <div class="row">
      <textarea id="input" rows="3" placeholder="Focus area (for audit), file:line or symbol (for why), or unified diff (for blast)..."></textarea>
    </div>
    <button id="run-btn" onclick="runQuery()">Run Cached 4M-Token Query</button>
  </div>
  <div class="card" id="result-card" style="display:none;">
    <div class="telemetry" id="telemetry"></div>
    <pre id="output"></pre>
  </div>
</div>
<script>
fetch('/api/meta').then(r => r.json()).then(m => {
  document.getElementById('repo-meta').textContent =
    `${m.repo_name} @ ${m.head_sha.slice(0,10)} | ${m.included_files_count} files + ${m.included_commits_count} commits | ~${m.total_est_tokens.toLocaleString()} tokens | x-session-id: ${m.session_id}`;
});
async function runQuery() {
  const btn = document.getElementById('run-btn');
  btn.disabled = true;
  btn.textContent = 'Querying SubQ Savant 1.4...';
  try {
    const res = await fetch('/api/query', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        mode: document.getElementById('mode').value,
        input: document.getElementById('input').value,
        reasoning_effort: document.getElementById('effort').value
      })
    });
    const data = await res.json();
    document.getElementById('result-card').style.display = 'block';
    if (data.usage) {
      const u = data.usage;
      document.getElementById('telemetry').textContent =
        `prompt: ${u.prompt_tokens.toLocaleString()} tok | cached: ${u.cached_tokens.toLocaleString()} (${(u.cache_hit_rate*100).toFixed(1)}%) | cost: $${u.estimated_cost_usd} | latency: ${u.latency_seconds}s`;
    }
    document.getElementById('output').textContent = JSON.stringify(data, null, 2);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Run Cached 4M-Token Query';
  }
}
</script>
</body>
</html>
"""


def serve_interactive_ui(
    corpus: PackedCorpus,
    client: SubQSavantClient,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    mock: bool = False,
) -> None:
    """Start a local HTTP server holding the packed 4M-token corpus in memory for cached queries."""
    query_count = {"n": 0}

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/" or self.path == "/index.html":
                raw = SERVER_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if self.path == "/api/meta":
                self._send_json(200, corpus.summary_dict())
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/api/query":
                self._send_json(404, {"error": "Not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8")
            try:
                req = json.loads(raw_body)
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            mode = req.get("mode", "audit")
            user_input = str(req.get("input", "")).strip()
            effort = str(req.get("reasoning_effort", "medium"))

            if mode == "why":
                task = build_why_task(user_input or "core architecture")
            elif mode == "blast":
                task = build_blast_task(user_input or "(empty diff)")
            else:
                task = build_audit_task(focus=user_input or None)

            query_count["n"] += 1
            try:
                parsed, reasoning, usage = client.analyze(
                    corpus,
                    task,
                    reasoning_effort=effort,
                    mock=mock,
                    simulate_cache_hit=(query_count["n"] > 1),
                )
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
                return

            findings = parse_findings(parsed)
            rag = evaluate_rag_blindspots(corpus, user_input or task, findings)
            report = ArchaeologyReport(
                mode=mode,
                query=user_input or mode,
                repo_summary=corpus.summary_dict(),
                executive_summary=str(parsed.get("executive_summary", "")),
                findings=findings,
                timeline_events=list(parsed.get("timeline_events") or []),
                reasoning_trace=reasoning,
                usage=usage,
                rag_comparison=rag,
            )
            self._send_json(200, report.to_dict())

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer((host, port), Handler)
    print(f"git-archaeologist live UI running at http://{host}:{port}")
    print(f"Loaded {corpus.repo_name} ({corpus.total_est_tokens:,} est. tokens, session={corpus.session_id})")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
