"""Deterministic 4M-token repository snapshot + deep chronological git history packer.

Engineered for SubQ Savant 1.4's 4,194,304-token context window and prefix caching
($0.01 / 1M cached input tokens). Output ordering is strictly deterministic so repeated
queries against the same repository state produce byte-identical prefixes.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Iterable

from .models import PackedCommit, PackedCorpus, PackedFile

# Conservative char-to-token ratio for code + unified diffs (~3.6 chars/token)
CHARS_PER_TOKEN = 3.6
DEFAULT_TOKEN_BUDGET = 3_200_000  # Leaves ~994K tokens headroom inside Savant's 4,194,304 window
DEFAULT_MAX_COMMITS = 1500
DEFAULT_MAX_PATCH_CHARS = 18_000  # Prevents a single vendored/lockfile commit from starving history

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "target",
        "vendor",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        "coverage",
        ".idea",
        ".vscode",
    }
)

SKIP_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".svg",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".whl",
        ".pyc",
        ".pyo",
        ".so",
        ".dylib",
        ".dll",
        ".exe",
        ".o",
        ".a",
        ".wasm",
        ".ttf",
        ".otf",
        ".woff",
        ".woff2",
        ".mp3",
        ".mp4",
        ".mov",
        ".avi",
        ".sqlite",
        ".db",
        ".parquet",
        ".bin",
        ".pt",
        ".pth",
        ".safetensors",
        ".gguf",
        ".onnx",
        ".min.js",
        ".min.css",
        ".map",
    }
)

SKIP_FILENAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "Cargo.lock",
        "poetry.lock",
        "uv.lock",
        "Pipfile.lock",
        "composer.lock",
        "Gemfile.lock",
        "go.sum",
    }
)


def estimate_tokens(text: str) -> int:
    """Estimate token count conservatively for source code and unified git diffs."""
    if not text:
        return 0
    return max(1, int(len(text) / CHARS_PER_TOKEN + 0.999))


def _run_git(repo_path: Path, args: list[str], check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_path),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def _should_skip_path(rel_path: str) -> bool:
    p = Path(rel_path)
    if any(part in SKIP_DIR_NAMES for part in p.parts):
        return True
    if p.name in SKIP_FILENAMES:
        return True
    lower = p.name.lower()
    if lower.endswith(".min.js") or lower.endswith(".min.css"):
        return True
    if p.suffix.lower() in SKIP_EXTENSIONS:
        return True
    return False


def _is_binary_bytes(sample: bytes) -> bool:
    if b"\x00" in sample:
        return True
    return False


def _number_lines(content: str) -> str:
    lines = content.splitlines()
    return "\n".join(f"{idx:4d} | {line}" for idx, line in enumerate(lines, start=1))


def _compute_session_id(
    repo_name: str, head_sha: str, token_budget: int, max_commits: int, prefix_hash: str
) -> str:
    raw = f"git-archaeologist:{repo_name}:{head_sha}:{token_budget}:{max_commits}:{prefix_hash}"
    return "ga-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _list_tracked_files(repo_path: Path) -> list[str]:
    out = _run_git(repo_path, ["ls-files", "-z"], check=True)
    files = [f for f in out.split("\x00") if f]
    files.sort()  # Strictly deterministic ordering for Savant prefix caching
    return files


def _collect_commits(
    repo_path: Path,
    max_commits: int,
    max_patch_chars: int,
    history_token_budget: int,
) -> tuple[int, list[tuple[PackedCommit, str]]]:
    """Collect commits chronologically (oldest -> newest) within history_token_budget."""
    count_str = _run_git(repo_path, ["rev-list", "--count", "HEAD"], check=True).strip()
    total_available = int(count_str) if count_str.isdigit() else 0
    if total_available == 0 or max_commits <= 0 or history_token_budget <= 0:
        return total_available, []

    # Pull up to max_commits most recent commits, then pack newest-first into budget,
    # then reverse to chronological (oldest -> newest) so Savant reads evolution naturally.
    delim_commit = "<<<GA_COMMIT_START>>>"
    delim_body = "<<<GA_BODY_END>>>"
    fmt = f"{delim_commit}%n%H%n%h%n%aI%n%an%n%s%n%b{delim_body}"

    log_out = _run_git(
        repo_path,
        [
            "log",
            f"-n{max_commits}",
            "--find-renames=50%",
            "--stat",
            "--patch",
            "--no-color",
            f"--format={fmt}",
            "--",
            ".",
        ],
        check=True,
    )

    raw_chunks = [c for c in log_out.split(delim_commit) if c.strip()]
    selected: list[tuple[PackedCommit, str]] = []
    used_tokens = 0

    for chunk in raw_chunks:
        if delim_body not in chunk:
            continue
        header_part, patch_part = chunk.split(delim_body, 1)
        header_lines = header_part.lstrip("\n").splitlines()
        if len(header_lines) < 5:
            continue
        sha = header_lines[0].strip()
        short_sha = header_lines[1].strip()
        date = header_lines[2].strip()
        author = header_lines[3].strip()
        subject = header_lines[4].strip()
        body = "\n".join(header_lines[5:]).strip()

        patch_clean = patch_part.strip()
        # Extract changed files from diff headers
        files_changed: list[str] = []
        for line in patch_clean.splitlines():
            if line.startswith("diff --git "):
                parts = line.split()
                if len(parts) >= 4:
                    b_path = parts[3][2:] if parts[3].startswith("b/") else parts[3]
                    if b_path not in files_changed:
                        files_changed.append(b_path)

        if len(patch_clean) > max_patch_chars:
            patch_clean = (
                patch_clean[:max_patch_chars]
                + f"\n... [patch truncated at {max_patch_chars} chars; full diff was {len(patch_clean)} chars]"
            )

        block_lines = [
            f'<commit sha="{short_sha}" full_sha="{sha}" date="{date}" author="{author}">',
            f"Subject: {subject}",
        ]
        if body:
            block_lines.append(f"Message:\n{body}")
        if files_changed:
            block_lines.append(f"Files: {', '.join(files_changed[:25])}")
        if patch_clean:
            block_lines.append("Diff:")
            block_lines.append(patch_clean)
        block_lines.append("</commit>")
        rendered = "\n".join(block_lines)
        tok = estimate_tokens(rendered)

        if used_tokens + tok > history_token_budget:
            # If we haven't added anything yet, truncate to fit so at least 1 commit is included
            if not selected:
                max_chars = max(500, int(history_token_budget * CHARS_PER_TOKEN))
                rendered = rendered[:max_chars] + "\n</commit>"
                tok = estimate_tokens(rendered)
            else:
                break

        used_tokens += tok
        selected.append(
            (
                PackedCommit(
                    sha=sha,
                    short_sha=short_sha,
                    date=date,
                    author=author,
                    subject=subject,
                    files_changed=files_changed,
                    chars=len(rendered),
                    est_tokens=tok,
                ),
                rendered,
            )
        )

    # Reverse to chronological order (oldest -> newest) for natural evolutionary reasoning
    selected.reverse()
    return total_available, selected


def pack_repository(
    repo_path: str | Path,
    *,
    token_budget: int = DEFAULT_TOKEN_BUDGET,
    max_commits: int = DEFAULT_MAX_COMMITS,
    snapshot_ratio: float = 0.50,
    max_file_bytes: int = 400_000,
    max_patch_chars: int = DEFAULT_MAX_PATCH_CHARS,
    include_paths: Iterable[str] | None = None,
) -> PackedCorpus:
    """Pack an entire git repository snapshot + chronological commit history into a single prompt prefix.

    Args:
        repo_path: Path to a local git repository.
        token_budget: Maximum estimated tokens for the combined prefix (default 3.2M for Savant 4M).
        max_commits: Maximum number of commits to inspect from HEAD backwards.
        snapshot_ratio: Fraction of token_budget reserved for HEAD files before allocating the rest to git history.
        max_file_bytes: Skip individual tracked files larger than this byte threshold.
        max_patch_chars: Per-commit patch truncation cap to avoid lockfile bloat.
        include_paths: Optional path prefixes to restrict packing (e.g., ["src/", "tests/"]).
    """
    root = Path(repo_path).resolve()
    if not (root / ".git").exists():
        # Support worktrees or subdirectories inside a git repo
        top = _run_git(root, ["rev-parse", "--show-toplevel"], check=True).strip()
        root = Path(top).resolve()

    repo_name = root.name
    head_sha = _run_git(root, ["rev-parse", "HEAD"], check=True).strip()
    branch = _run_git(root, ["rev-parse", "--abbrev-ref", "HEAD"], check=True).strip()

    tracked = _list_tracked_files(root)
    if include_paths:
        prefixes = tuple(include_paths)
        tracked = [f for f in tracked if f.startswith(prefixes)]

    snapshot_budget = max(1_000, int(token_budget * snapshot_ratio))
    included_files: list[PackedFile] = []
    file_blocks: list[str] = []
    skipped_files = 0
    snapshot_tokens = 0

    for rel in tracked:
        if _should_skip_path(rel):
            skipped_files += 1
            continue
        full_path = root / rel
        if not full_path.is_file():
            skipped_files += 1
            continue
        try:
            size = full_path.stat().st_size
            if size == 0 or size > max_file_bytes:
                skipped_files += 1
                continue
            raw = full_path.read_bytes()
        except OSError:
            skipped_files += 1
            continue
        if _is_binary_bytes(raw[:4096]):
            skipped_files += 1
            continue

        text = raw.decode("utf-8", errors="replace")
        numbered = _number_lines(text)
        block = f'<file path="{rel}" lines="{len(text.splitlines())}">\n{numbered}\n</file>'
        tok = estimate_tokens(block)

        if snapshot_tokens + tok > snapshot_budget:
            skipped_files += 1
            continue

        snapshot_tokens += tok
        included_files.append(
            PackedFile(
                path=rel,
                lines=len(text.splitlines()),
                chars=len(block),
                est_tokens=tok,
            )
        )
        file_blocks.append(block)

    # Give all remaining budget (including unused snapshot budget!) to deep git history
    history_budget = max(1_000, token_budget - snapshot_tokens - 2_000)
    total_commits_available, commit_entries = _collect_commits(
        root,
        max_commits=max_commits,
        max_patch_chars=max_patch_chars,
        history_token_budget=history_budget,
    )
    included_commits = [c for c, _ in commit_entries]
    commit_blocks = [rendered for _, rendered in commit_entries]
    history_tokens = sum(c.est_tokens for c in included_commits)

    header = (
        f'<repository name="{repo_name}" branch="{branch}" head="{head_sha}" '
        f'files="{len(included_files)}" commits="{len(included_commits)}">\n'
        "<!-- Packed chronologically for SubQ Savant 1.4 4M-token single-pass forensics -->\n"
    )
    snapshot_section = "<head_snapshot>\n" + "\n".join(file_blocks) + "\n</head_snapshot>"
    history_section = (
        "<chronological_git_history order=\"oldest_to_newest\">\n"
        + "\n".join(commit_blocks)
        + "\n</chronological_git_history>"
    )
    prefix_text = f"{header}{snapshot_section}\n{history_section}\n</repository>"
    total_est_tokens = estimate_tokens(prefix_text)

    prefix_hash = hashlib.sha256(prefix_text.encode("utf-8")).hexdigest()[:16]
    session_id = _compute_session_id(repo_name, head_sha, token_budget, max_commits, prefix_hash)

    return PackedCorpus(
        repo_name=repo_name,
        repo_path=str(root),
        head_sha=head_sha,
        branch=branch,
        session_id=session_id,
        token_budget=token_budget,
        total_files_in_repo=len(tracked),
        included_files=included_files,
        skipped_files=skipped_files,
        total_commits_available=total_commits_available,
        included_commits=included_commits,
        snapshot_tokens=snapshot_tokens,
        history_tokens=history_tokens,
        total_est_tokens=total_est_tokens,
        prefix_text=prefix_text,
    )


def get_working_diff(repo_path: str | Path, ref: str | None = None) -> str:
    """Return a unified git diff (staged+unstaged, or against a ref like HEAD~1 or main)."""
    root = Path(repo_path).resolve()
    if ref:
        return _run_git(root, ["diff", "--no-color", ref], check=True)
    staged = _run_git(root, ["diff", "--cached", "--no-color"], check=True)
    unstaged = _run_git(root, ["diff", "--no-color"], check=True)
    combined = "\n".join(part for part in (staged.strip(), unstaged.strip()) if part)
    if not combined:
        # Fall back to HEAD~1..HEAD so users can immediately test blast radius on the latest commit
        combined = _run_git(root, ["show", "--no-color", "--format=", "HEAD"], check=False)
    return combined.strip()


def clone_remote_repo(url: str, dest_dir: str | Path, depth: int | None = None) -> Path:
    """Clone a remote Git repository locally for archaeology."""
    dest = Path(dest_dir).resolve()
    args = ["clone"]
    if depth and depth > 0:
        args.extend(["--depth", str(depth)])
    args.extend([url, str(dest)])
    proc = subprocess.run(
        ["git", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git clone failed: {proc.stderr.strip()}")
    return dest
