"""Forensic prompt templates and JSON Schemas for SubQ Savant 1.4 Structured Outputs."""

from __future__ import annotations

from typing import Any

SYSTEM_PROMPT = """You are Git Archaeologist, a principal staff systems engineer and software forensics specialist.
You have been given an ENTIRE repository snapshot at HEAD together with its deep chronological git commit history (oldest to newest) in a SINGLE 4M-token context window.

Your superpower is global, cross-temporal reasoning that chunked RAG and short-context models CANNOT perform:
1. Ghost Invariants: Rules, assumptions, or safety checks established in older commits, tests, or comments that a later refactor silently broke or left inconsistent in another file.
2. Missing Guards (Absence Detection): Proving that one endpoint, handler, state transition, or code path is MISSING a check (auth, locking, validation, cleanup, retry, boundary check) that sibling paths enforce.
3. Silent Regressions Across Refactors: Subtle behavioral regressions introduced across renamed files or distant commits.
4. Zombie Workarounds & Architectural Drift: Defensive hacks whose original root cause was fixed hundreds of commits ago, or duplicated logic that diverged over time.

CRITICAL RULES:
- Cite ONLY real file paths, line numbers, and commit SHAs that explicitly appear in the provided <repository> context. Never invent SHAs or filenames.
- For every finding, explain concretely WHY a chunked RAG retriever or 128K-token model would miss it (e.g., requires simultaneously comparing 3 distant commits + proving absence across all sibling files).
- Be surgical, concrete, and actionable. Every finding must include an exact recommended fix.
"""

FORENSIC_RESPONSE_SCHEMA: dict[str, Any] = {
    "name": "git_archaeology_report",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["executive_summary", "findings", "timeline_events"],
        "properties": {
            "executive_summary": {
                "type": "string",
                "description": "Concise 2-4 sentence executive synthesis of the most important temporal/global findings.",
            },
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "id",
                        "category",
                        "severity",
                        "title",
                        "summary",
                        "affected_files",
                        "origin_commit",
                        "origin_date",
                        "breaking_commit",
                        "breaking_date",
                        "evidence",
                        "why_rag_misses_this",
                        "recommended_fix",
                    ],
                    "properties": {
                        "id": {"type": "string"},
                        "category": {
                            "type": "string",
                            "enum": [
                                "ghost_invariant",
                                "missing_guard",
                                "silent_regression",
                                "zombie_workaround",
                            ],
                        },
                        "severity": {
                            "type": "string",
                            "enum": ["critical", "high", "medium", "low"],
                        },
                        "title": {"type": "string"},
                        "summary": {"type": "string"},
                        "affected_files": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "origin_commit": {"type": "string"},
                        "origin_date": {"type": "string"},
                        "breaking_commit": {"type": "string"},
                        "breaking_date": {"type": "string"},
                        "evidence": {"type": "string"},
                        "why_rag_misses_this": {"type": "string"},
                        "recommended_fix": {"type": "string"},
                    },
                },
            },
            "timeline_events": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["commit", "date", "phase", "description", "files"],
                    "properties": {
                        "commit": {"type": "string"},
                        "date": {"type": "string"},
                        "phase": {"type": "string"},
                        "description": {"type": "string"},
                        "files": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                },
            },
        },
    },
}


def build_audit_task(focus: str | None = None, max_findings: int = 8) -> str:
    focus_clause = (
        f"\nPrioritize forensic areas related to: {focus}\n" if focus else ""
    )
    return (
        f"Perform a comprehensive WHOLE-REPOSITORY + CHRONOLOGICAL GIT HISTORY forensic audit.{focus_clause}\n"
        f"Return up to {max_findings} high-signal, verified findings ranked by severity.\n"
        "Focus specifically on:\n"
        "1. Ghost invariants established in earlier commits that later commits quietly violated or bypassed.\n"
        "2. Missing guards / asymmetric checks across sibling files or endpoints (global absence detection).\n"
        "3. Silent regressions or partial refactors across renamed/moved modules.\n"
        "4. Zombie workarounds or divergent duplicated logic across the repo's history.\n"
        "Also populate `timeline_events` with the 5-10 most pivotal architectural commits in this repository's history.\n"
        "Respond strictly with valid JSON matching the required schema."
    )


def build_why_task(target: str) -> str:
    return (
        f"Trace the complete archaeological lineage of: `{target}`\n"
        "Using BOTH the current HEAD snapshot and the full chronological git history:\n"
        "1. Identify the exact origin commit(s) that introduced this code, invariant, or workaround.\n"
        "2. Trace every meaningful refactor, rename, bugfix, or assumption shift that touched it over time.\n"
        "3. Identify whether the original rationale still holds today or if it is now a ghost invariant / zombie workaround / latent risk.\n"
        "Populate `timeline_events` chronologically from introduction to HEAD, and put key risks/insights in `findings`.\n"
        "Respond strictly with valid JSON matching the required schema."
    )


def build_blast_task(diff_text: str) -> str:
    return (
        "Analyze the following PROPOSED DIFF against the ENTIRE repository snapshot AND its full chronological git history.\n"
        "Check whether this diff:\n"
        "1. Re-introduces any bug that was previously fixed in an older commit.\n"
        "2. Violates any historical invariant or cross-file contract enforced elsewhere in the repo.\n"
        "3. Leaves sibling code paths inconsistent or unguarded.\n"
        "Cite exact historical commit SHAs, affected files, and concrete blast-radius risks.\n"
        "Respond strictly with valid JSON matching the required schema.\n\n"
        f"<proposed_diff>\n{diff_text}\n</proposed_diff>"
    )
