"""Tests for deterministic 4M-token repository + chronological git history packing."""

from __future__ import annotations

import subprocess
from pathlib import Path

from git_archaeologist.packer import get_working_diff, pack_repository


def _init_sample_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "sample-repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(
            ["git", *args],
            cwd=str(repo),
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={
                "GIT_AUTHOR_NAME": "Test Dev",
                "GIT_AUTHOR_EMAIL": "dev@example.com",
                "GIT_COMMITTER_NAME": "Test Dev",
                "GIT_COMMITTER_EMAIL": "dev@example.com",
                "PATH": "/usr/bin:/bin:/usr/local/bin",
            },
        )

    git("init")
    (repo / "src").mkdir()
    (repo / "src" / "auth.py").write_text(
        "def verify_token(tok: str) -> bool:\n    # Invariant: reject empty tokens\n    return bool(tok and tok.startswith('sk_'))\n",
        encoding="utf-8",
    )
    (repo / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
    (repo / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    git("add", ".")
    git("commit", "-m", "feat: add initial token verification invariant")

    (repo / "src" / "routes.py").write_text(
        "from src.auth import verify_token\n\ndef public_export(req):\n    return {'ok': True}  # missing verify_token!\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-m", "feat: add export endpoint without auth check")

    # Rename auth.py -> security.py to verify rename tracking
    git("mv", "src/auth.py", "src/security.py")
    git("commit", "-m", "refactor: rename auth.py to security.py")
    return repo


def test_pack_repository_is_deterministic_and_skips_binaries_and_lockfiles(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)

    corpus_a = pack_repository(repo, token_budget=200_000, max_commits=50)
    corpus_b = pack_repository(repo, token_budget=200_000, max_commits=50)

    assert corpus_a.session_id == corpus_b.session_id
    assert corpus_a.prefix_text == corpus_b.prefix_text
    assert corpus_a.session_id.startswith("ga-")

    included_paths = [f.path for f in corpus_a.included_files]
    assert "src/security.py" in included_paths
    assert "src/routes.py" in included_paths
    assert "package-lock.json" not in included_paths
    assert "logo.png" not in included_paths
    assert corpus_a.skipped_files >= 2

    # Verify chronological ordering (oldest -> newest)
    assert len(corpus_a.included_commits) == 3
    assert "initial token verification" in corpus_a.included_commits[0].subject
    assert "rename auth.py" in corpus_a.included_commits[-1].subject
    assert "<head_snapshot>" in corpus_a.prefix_text
    assert '<chronological_git_history order="oldest_to_newest">' in corpus_a.prefix_text


def test_get_working_diff_falls_back_to_head_commit(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    diff = get_working_diff(repo)
    assert "security.py" in diff
