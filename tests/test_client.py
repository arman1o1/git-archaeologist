"""Tests for SubQ Savant 1.4 HTTP client payload compliance, telemetry, and offline mock mode."""

from __future__ import annotations

from pathlib import Path

import pytest

from git_archaeologist.client import SubQSavantClient, parse_findings
from git_archaeologist.models import SavantUsage
from git_archaeologist.packer import pack_repository
from git_archaeologist.prompts import build_audit_task
from tests.test_packer import _init_sample_repo


def test_savant_payload_omits_max_tokens_and_uses_structured_schema(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    corpus = pack_repository(repo)
    client = SubQSavantClient(api_key="test-key")
    payload = client.build_payload(corpus, build_audit_task(), reasoning_effort="high")

    assert payload["model"] == "subq-savant-1.4"
    assert payload["reasoning_effort"] == "high"
    # Critical Savant rule: omit max_tokens by default and never send max_completion_tokens
    assert "max_tokens" not in payload
    assert "max_completion_tokens" not in payload
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["name"] == "git_archaeology_report"
    assert len(payload["messages"]) == 4


def test_savant_rejects_invalid_reasoning_effort(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    corpus = pack_repository(repo)
    client = SubQSavantClient(api_key="test-key")
    with pytest.raises(ValueError):
        client.build_payload(corpus, "audit", reasoning_effort="none")


def test_usage_cost_and_cache_savings_math() -> None:
    usage = SavantUsage(
        model="subq-savant-1.4",
        prompt_tokens=3_000_000,
        cached_tokens=2_850_000,
        completion_tokens=4_000,
        reasoning_tokens=2_500,
        latency_seconds=12.4,
    )
    assert usage.uncached_prompt_tokens == 150_000
    assert round(usage.cache_hit_rate, 2) == 0.95
    # 0.15M * $0.10 + 2.85M * $0.01 + 0.004M * $0.50 = $0.015 + $0.0285 + $0.002 = $0.0455
    assert abs(usage.estimated_cost_usd - 0.0455) < 1e-6
    assert usage.savings_multiplier > 100.0


def test_mock_analyze_returns_structured_findings(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    corpus = pack_repository(repo)
    client = SubQSavantClient()
    parsed, reasoning, usage = client.analyze(corpus, build_audit_task(), mock=True, simulate_cache_hit=True)
    findings = parse_findings(parsed)
    assert len(findings) >= 2
    assert usage.mock is True
    assert usage.cached_tokens > 0
    assert reasoning
