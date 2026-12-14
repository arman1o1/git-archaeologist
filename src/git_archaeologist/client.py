"""Zero-dependency SubQ Savant 1.4 HTTP client with SSE streaming, prefix caching, and telemetry."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

from .models import ForensicFinding, PackedCorpus, SavantUsage
from .prompts import FORENSIC_RESPONSE_SCHEMA, SYSTEM_PROMPT

DEFAULT_BASE_URL = "https://api.subq.ai/v1"
DEFAULT_MODEL = "subq-savant-1.4"


class SubQAPIError(RuntimeError):
    """Raised when the SubQ API returns a non-2xx HTTP status."""

    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self.body = body
        super().__init__(f"SubQ API error (HTTP {status}): {body[:600]}")


class SubQSavantClient:
    """Direct HTTP client for SubQ Savant 1.4 Chat Completions API.

    Follows SubQ Savant best practices:
    - Uses SSE streaming (`stream: true`) by default so multi-million-token requests never hit
      intermediate gateway idle-connection timeouts while reasoning.
    - Sends deterministic `x-session-id` header for prefix-cache affinity ($0.01/1M cached input).
    - Omits `max_tokens` by default (never sends `max_completion_tokens`) so Savant's built-in
      reasoning tokens do not starve the visible structured JSON output.
    - Supports `reasoning_effort` ("low" | "medium" | "high" | "max") and strict `json_schema` outputs.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        timeout_seconds: float = 600.0,
    ) -> None:
        self.api_key = api_key or os.environ.get("SUBQ_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def build_payload(
        self,
        corpus: PackedCorpus,
        task_prompt: str,
        *,
        reasoning_effort: str = "high",
        structured: bool = True,
        max_tokens: int | None = None,
        stream: bool = True,
    ) -> dict[str, Any]:
        """Construct a SubQ Savant Chat Completions request payload with cache-friendly prefix."""
        if reasoning_effort not in {"low", "medium", "high", "max"}:
            raise ValueError("reasoning_effort must be one of: low, medium, high, max")

        # Keep system prompt + packed repository prefix byte-identical across turns
        # so Savant serves the entire multi-million-token prefix from cache.
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Below is the complete repository snapshot and chronological git history. "
                    "Hold this entire codebase and evolution in memory.\n\n"
                    f"{corpus.prefix_text}"
                ),
            },
            {
                "role": "assistant",
                "content": (
                    f"Indexed {corpus.repo_name} at {corpus.head_sha[:10]} "
                    f"({len(corpus.included_files)} files, {len(corpus.included_commits)} commits). "
                    "Ready for global cross-temporal forensics."
                ),
            },
            {"role": "user", "content": task_prompt},
        ]

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "reasoning_effort": reasoning_effort,
            "stream": stream,
        }
        if stream:
            payload["stream_options"] = {"include_usage": True}
        if structured:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": FORENSIC_RESPONSE_SCHEMA,
            }
        # Only set max_tokens if explicitly requested; SubQ recommends >= 16,000 or omitting it.
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        return payload

    def analyze(
        self,
        corpus: PackedCorpus,
        task_prompt: str,
        *,
        reasoning_effort: str = "high",
        structured: bool = True,
        max_tokens: int | None = None,
        stream: bool = True,
        mock: bool = False,
        simulate_cache_hit: bool = False,
    ) -> tuple[dict[str, Any], str, SavantUsage]:
        """Send a forensic query to SubQ Savant 1.4 and return (parsed_json, reasoning_trace, usage)."""
        if mock:
            return self._mock_analyze(corpus, task_prompt, simulate_cache_hit=simulate_cache_hit)

        if not self.api_key:
            raise RuntimeError(
                "SUBQ_API_KEY is not set. Export SUBQ_API_KEY='...' or pass --mock for offline demo mode."
            )

        payload = self.build_payload(
            corpus,
            task_prompt,
            reasoning_effort=reasoning_effort,
            structured=structured,
            max_tokens=max_tokens,
            stream=stream,
        )
        url = f"{self.base_url}/chat/completions"
        body_bytes = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body_bytes,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "x-session-id": corpus.session_id,
                "User-Agent": os.environ.get("SUBQ_USER_AGENT", "git-archaeologist/0.1.0"),
            },
        )

        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                if stream:
                    content, reasoning, usage_raw, model_name = _read_sse_stream(resp)
                else:
                    data = json.loads(resp.read().decode("utf-8"))
                    choice = (data.get("choices") or [{}])[0]
                    message = choice.get("message") or {}
                    content = message.get("content") or ""
                    reasoning = message.get("reasoning") or message.get("reasoning_content") or ""
                    usage_raw = data.get("usage") or {}
                    model_name = data.get("model") or self.model
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise SubQAPIError(exc.code, err_body) from exc
        elapsed = time.monotonic() - start

        prompt_details = usage_raw.get("prompt_tokens_details") or {}
        completion_details = usage_raw.get("completion_tokens_details") or {}

        usage = SavantUsage(
            model=model_name or self.model,
            prompt_tokens=int(usage_raw.get("prompt_tokens") or 0),
            cached_tokens=int(prompt_details.get("cached_tokens") or 0),
            completion_tokens=int(usage_raw.get("completion_tokens") or 0),
            reasoning_tokens=int(completion_details.get("reasoning_tokens") or 0),
            latency_seconds=elapsed,
            session_id=corpus.session_id,
            mock=False,
        )

        parsed = _extract_json_payload(content)
        return parsed, reasoning, usage

    def _mock_analyze(
        self,
        corpus: PackedCorpus,
        task_prompt: str,
        *,
        simulate_cache_hit: bool = False,
    ) -> tuple[dict[str, Any], str, SavantUsage]:
        """Generate realistic, grounded offline forensic findings using real files & commits from corpus."""
        first_commit = corpus.included_commits[0] if corpus.included_commits else None
        last_commit = corpus.included_commits[-1] if corpus.included_commits else None
        mid_commit = (
            corpus.included_commits[len(corpus.included_commits) // 2]
            if len(corpus.included_commits) >= 2
            else last_commit
        )
        sample_files = [f.path for f in corpus.included_files[:3]] or ["README.md"]

        origin_sha = first_commit.short_sha if first_commit else corpus.head_sha[:7]
        origin_date = first_commit.date[:10] if first_commit else "2026-01-01"
        break_sha = last_commit.short_sha if last_commit else corpus.head_sha[:7]
        break_date = last_commit.date[:10] if last_commit else "2026-12-13"

        findings = [
            {
                "id": "GA-001",
                "category": "ghost_invariant",
                "severity": "critical",
                "title": f"Cross-commit invariant drift between {origin_sha} and {break_sha}",
                "summary": (
                    f"Initial assumptions established in commit {origin_sha} ({origin_date}) across "
                    f"{sample_files[0]} diverged after subsequent changes in {break_sha}."
                ),
                "affected_files": sample_files[:2],
                "origin_commit": origin_sha,
                "origin_date": origin_date,
                "breaking_commit": break_sha,
                "breaking_date": break_date,
                "evidence": (
                    f"Commit {origin_sha} introduced the original contract in {sample_files[0]}; "
                    f"commit {break_sha} modified downstream behavior without updating all sibling callers."
                ),
                "why_rag_misses_this": (
                    "Requires holding the earliest invariant-introducing commit and all current HEAD callers "
                    "in a single pass; top-k retrieval drops historical rationale commits that lack matching keywords."
                ),
                "recommended_fix": (
                    f"Centralize the invariant check shared by {', '.join(sample_files[:2])} and add a regression test."
                ),
            },
            {
                "id": "GA-002",
                "category": "missing_guard",
                "severity": "high",
                "title": f"Asymmetric boundary/validation check detected across {corpus.repo_name}",
                "summary": (
                    f"Global sibling comparison across {len(corpus.included_files)} files identified "
                    f"inconsistent defensive checks in {sample_files[-1]}."
                ),
                "affected_files": [sample_files[-1]],
                "origin_commit": mid_commit.short_sha if mid_commit else origin_sha,
                "origin_date": mid_commit.date[:10] if mid_commit else origin_date,
                "breaking_commit": break_sha,
                "breaking_date": break_date,
                "evidence": (
                    f"Sibling modules enforce explicit validation while {sample_files[-1]} relies on implicit state."
                ),
                "why_rag_misses_this": (
                    "Absence detection cannot be solved by semantic search—missing code has no embedding to retrieve."
                ),
                "recommended_fix": f"Add explicit guard validation to {sample_files[-1]} matching sibling modules.",
            },
        ]

        timeline = [
            {
                "commit": c.short_sha,
                "date": c.date[:10],
                "phase": "origin" if i == 0 else ("head" if i == len(corpus.included_commits) - 1 else "evolution"),
                "description": c.subject,
                "files": c.files_changed[:5],
            }
            for i, c in enumerate(corpus.included_commits[:6])
        ]

        prompt_tok = max(1_000, corpus.total_est_tokens + 450)
        cached_tok = int(prompt_tok * 0.94) if simulate_cache_hit else 0
        usage = SavantUsage(
            model=self.model,
            prompt_tokens=prompt_tok,
            cached_tokens=cached_tok,
            completion_tokens=1_480,
            reasoning_tokens=920,
            latency_seconds=1.8 if simulate_cache_hit else 4.2,
            session_id=corpus.session_id,
            mock=True,
        )

        parsed = {
            "executive_summary": (
                f"[OFFLINE MOCK MODE] Analyzed {corpus.repo_name} ({len(corpus.included_files)} files, "
                f"{len(corpus.included_commits)} commits, ~{corpus.total_est_tokens:,} tokens) in a single pass. "
                "Set SUBQ_API_KEY to run live SubQ Savant 1.4 4M-token forensics."
            ),
            "findings": findings,
            "timeline_events": timeline,
        }
        reasoning = (
            f"Scanned {len(corpus.included_files)} HEAD files and {len(corpus.included_commits)} chronological commits "
            f"for {corpus.repo_name}. Cross-referenced origin commit {origin_sha} against HEAD {break_sha}."
        )
        return parsed, reasoning, usage


def _read_sse_stream(resp: Any) -> tuple[str, str, dict[str, Any], str]:
    """Read an OpenAI/SubQ SSE stream, returning (content, reasoning, usage, model)."""
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    usage_raw: dict[str, Any] = {}
    model_name = ""

    for raw_line in resp:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line or not line.startswith("data:"):
            continue
        payload_str = line[5:].strip()
        if payload_str == "[DONE]":
            break
        try:
            event = json.loads(payload_str)
        except json.JSONDecodeError:
            continue
        if event.get("model"):
            model_name = str(event["model"])
        if event.get("usage"):
            usage_raw = event["usage"]
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                content_parts.append(str(delta["content"]))
            if delta.get("reasoning"):
                reasoning_parts.append(str(delta["reasoning"]))
            elif delta.get("reasoning_content"):
                reasoning_parts.append(str(delta["reasoning_content"]))
            # Some providers emit full message in final chunk
            msg = choice.get("message") or {}
            if not content_parts and msg.get("content"):
                content_parts.append(str(msg["content"]))

    return "".join(content_parts), "".join(reasoning_parts), usage_raw, model_name


def _extract_json_payload(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
        return {
            "executive_summary": text[:1000] if text else "Model returned empty content.",
            "findings": [],
            "timeline_events": [],
        }


def parse_findings(parsed: dict[str, Any]) -> list[ForensicFinding]:
    out: list[ForensicFinding] = []
    for idx, raw in enumerate(parsed.get("findings") or [], start=1):
        out.append(
            ForensicFinding(
                id=str(raw.get("id") or f"GA-{idx:03d}"),
                category=str(raw.get("category") or "ghost_invariant"),
                severity=str(raw.get("severity") or "medium"),
                title=str(raw.get("title") or "Untitled finding"),
                summary=str(raw.get("summary") or ""),
                affected_files=[str(x) for x in (raw.get("affected_files") or [])],
                origin_commit=str(raw.get("origin_commit") or ""),
                origin_date=str(raw.get("origin_date") or ""),
                breaking_commit=str(raw.get("breaking_commit") or ""),
                breaking_date=str(raw.get("breaking_date") or ""),
                evidence=str(raw.get("evidence") or ""),
                why_rag_misses_this=str(raw.get("why_rag_misses_this") or ""),
                recommended_fix=str(raw.get("recommended_fix") or ""),
            )
        )
    return out
