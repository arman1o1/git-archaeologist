"""Typed data models for repository packing, Savant telemetry, forensic findings, and RAG benchmarks."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class PackedFile:
    path: str
    lines: int
    chars: int
    est_tokens: int


@dataclass(frozen=True)
class PackedCommit:
    sha: str
    short_sha: str
    date: str
    author: str
    subject: str
    files_changed: list[str]
    chars: int
    est_tokens: int


@dataclass
class PackedCorpus:
    repo_name: str
    repo_path: str
    head_sha: str
    branch: str
    session_id: str
    token_budget: int
    total_files_in_repo: int
    included_files: list[PackedFile]
    skipped_files: int
    total_commits_available: int
    included_commits: list[PackedCommit]
    snapshot_tokens: int
    history_tokens: int
    total_est_tokens: int
    prefix_text: str

    def summary_dict(self) -> dict[str, Any]:
        return {
            "repo_name": self.repo_name,
            "head_sha": self.head_sha,
            "branch": self.branch,
            "session_id": self.session_id,
            "token_budget": self.token_budget,
            "total_files_in_repo": self.total_files_in_repo,
            "included_files_count": len(self.included_files),
            "skipped_files": self.skipped_files,
            "total_commits_available": self.total_commits_available,
            "included_commits_count": len(self.included_commits),
            "snapshot_tokens": self.snapshot_tokens,
            "history_tokens": self.history_tokens,
            "total_est_tokens": self.total_est_tokens,
        }


@dataclass
class SavantUsage:
    model: str
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    latency_seconds: float = 0.0
    session_id: str = ""
    mock: bool = False

    # SubQ Savant 1.4 list pricing (USD per 1M tokens)
    INPUT_PRICE_PER_M: float = 0.10
    CACHED_INPUT_PRICE_PER_M: float = 0.01
    OUTPUT_PRICE_PER_M: float = 0.50
    # Reference dense-attention frontier pricing (e.g., $3.00/M input, $15.00/M output)
    FRONTIER_INPUT_PRICE_PER_M: float = 3.00
    FRONTIER_OUTPUT_PRICE_PER_M: float = 15.00

    @property
    def uncached_prompt_tokens(self) -> int:
        return max(0, self.prompt_tokens - self.cached_tokens)

    @property
    def cache_hit_rate(self) -> float:
        if self.prompt_tokens <= 0:
            return 0.0
        return self.cached_tokens / self.prompt_tokens

    @property
    def estimated_cost_usd(self) -> float:
        return (
            (self.uncached_prompt_tokens / 1_000_000) * self.INPUT_PRICE_PER_M
            + (self.cached_tokens / 1_000_000) * self.CACHED_INPUT_PRICE_PER_M
            + (self.completion_tokens / 1_000_000) * self.OUTPUT_PRICE_PER_M
        )

    @property
    def dense_frontier_cost_usd(self) -> float:
        return (
            (self.prompt_tokens / 1_000_000) * self.FRONTIER_INPUT_PRICE_PER_M
            + (self.completion_tokens / 1_000_000) * self.FRONTIER_OUTPUT_PRICE_PER_M
        )

    @property
    def savings_multiplier(self) -> float:
        if self.estimated_cost_usd <= 0:
            return 0.0
        return self.dense_frontier_cost_usd / self.estimated_cost_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "cached_tokens": self.cached_tokens,
            "uncached_prompt_tokens": self.uncached_prompt_tokens,
            "cache_hit_rate": round(self.cache_hit_rate, 4),
            "completion_tokens": self.completion_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "latency_seconds": round(self.latency_seconds, 2),
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "dense_frontier_cost_usd": round(self.dense_frontier_cost_usd, 4),
            "savings_multiplier": round(self.savings_multiplier, 1),
            "session_id": self.session_id,
            "mock": self.mock,
        }


@dataclass
class ForensicFinding:
    id: str
    category: str  # ghost_invariant | missing_guard | silent_regression | zombie_workaround
    severity: str  # critical | high | medium | low
    title: str
    summary: str
    affected_files: list[str]
    origin_commit: str
    origin_date: str
    breaking_commit: str
    breaking_date: str
    evidence: str
    why_rag_misses_this: str
    recommended_fix: str


@dataclass
class ArchaeologyReport:
    mode: str  # audit | why | blast | benchmark
    query: str
    repo_summary: dict[str, Any]
    executive_summary: str
    findings: list[ForensicFinding] = field(default_factory=list)
    timeline_events: list[dict[str, Any]] = field(default_factory=list)
    raw_answer: str = ""
    reasoning_trace: str = ""
    usage: SavantUsage | None = None
    rag_comparison: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "query": self.query,
            "repo_summary": self.repo_summary,
            "executive_summary": self.executive_summary,
            "findings": [asdict(f) for f in self.findings],
            "timeline_events": self.timeline_events,
            "raw_answer": self.raw_answer,
            "reasoning_trace": self.reasoning_trace,
            "usage": self.usage.to_dict() if self.usage else None,
            "rag_comparison": self.rag_comparison,
        }
