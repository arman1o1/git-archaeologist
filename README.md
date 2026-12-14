# git-archaeologist

**4M-token whole-repository + deep git-history forensics powered by SubQ Savant 1.4.**

Point `git-archaeologist` at any Git repository to pack **both the entire `HEAD` codebase and hundreds-to-thousands of chronological git commits** (up to 3.2M+ tokens in a single cached prefix) into one [SubQ Savant 1.4](https://subq.ai) requestâ€”uncovering cross-temporal bugs that chunked RAG and short-context models structurally cannot see.

> Built for **The Contextmaxxing Competition** (`#BuiltWithSavant` `#contest`).

---

## Live Proof: `fastapi/fastapi` (1.72M Tokens Â· 1 Request Â· \$0.025 Cached)

We ran `git-archaeologist audit` live on [`fastapi/fastapi`](https://github.com/fastapi/fastapi) (`a11076c7e2`) packing **all 61 core source files (`fastapi/`) + 900 chronological commits** into a single SubQ Savant 1.4 request (`docs/live_fastapi_audit.html`):

| Metric | Live SubQ Savant 1.4 Run |
| :--- | :--- |
| **Prompt Tokens (1 pass)** | **1,720,526 tokens** (1.72Ã— larger than 1M dense models) |
| **Prefix Cache Hit (`x-session-id`)** | **1,720,448 / 1,720,526 (100.0% hit)** |
| **Reasoning Tokens** | **11,410 reasoning tokens** |
| **Estimated Savant Cost** | **\$0.0251** (**214.8Ã— cheaper** than dense 1M+ pricing) |
| **Okapi BM25 RAG Blindspot Benchmark** | **RAG saw 0.0% of files & 1.8% of git history â†’ missed 6/6 findings** |

### Real Findings Uncovered in `fastapi/fastapi`
1. **`[HIGH] ghost_invariant`** â€” `fastapi/routing.py:298-322`: `id`-keyed endpoint-context cache violates FastAPI's own identity-check invariant enforced by `_UsesScopesCache` in another module (stale lookup risk across GC `id()` reuse).
2. **`[HIGH] zombie_workaround`** â€” `fastapi/_body_limit.py`: Starlette private-exception shim silently degrades to HTTP 500 if upstream exception names drift (`isinstance(x, ())` evaluates to `False` with no import-time guard).
3. **`[MEDIUM] missing_guard`** â€” `fastapi/dependencies/utils.py:639-678`: `_solve_generator` uses a bare `cast` on `fastapi_inner_astack` while every sibling consumer in `utils.py` and `routing.py` asserts `isinstance(..., AsyncExitStack)` â€” pure global absence detection.
4. **`[MEDIUM] silent_regression`** â€” `fastapi/dependencies/utils.py`: Alias-resolution logic is duplicated across three paths hundreds of lines apart with divergent empty-string semantics, explaining why commits `#16555â€“#16564` repeatedly patched the same invariant one path at a time.
5. **`[MEDIUM] zombie_workaround`** â€” `fastapi/routing.py:395-410`: Redundant `status_code` assignment masks path-operation precedence logic introduced in `#15937`.
6. **`[LOW] zombie_workaround`** â€” `fastapi/routing.py:142-181` vs `2378-2415`: Duplicated dependency-solving `AsyncExitStack` lifecycle ~2,000 lines apart with divergent scope-key restoration.

Open [`docs/live_fastapi_audit.html`](https://arman1o1.github.io/git-archaeologist/live_fastapi_audit.html) to explore the interactive SVG lineage graph, severity filters, Savant reasoning trace, and BM25 RAG blindspot table.

---

## Why This Requires 4M Context (And Why RAG Fails)

Standard AI coding assistants only inspect `HEAD` or retrieve top-*k* chunks via embeddings/BM25. That breaks down on two fundamental software-engineering problems:

1. **Cross-Temporal Ghost Invariants**: An older commit establishes a subtle safety invariant. A later refactor silently breaks or duplicates it across another module. Top-*k* retrieval never pulls both the historical commits and every affected sibling caller into the same window.
2. **Global Absence Detection ("Find What Is Missing")**: Semantic search can only retrieve code that *exists*. It cannot prove that one handler is **missing** an `assert` or auth check enforced across all sibling paths.

---

## How We Used SubQ Savant 1.4

`git-archaeologist` is built specifically around SubQ Savant 1.4's architecture and API semantics (zero external runtime dependenciesâ€”pure Python 3.10+ stdlib):

- **4,194,304-Token Single-Pass Window (`subq-savant-1.4`)**: `packer.py` packs tracked source files (with line numbers, skipping binaries/lockfiles) plus chronological `git log --find-renames=50% --stat --patch` up to a configurable token budget (default 3.2M tokens).
- **SSE Streaming by Default (`stream: true`, `include_usage: true`)**: Streams reasoning and JSON deltas continuously so multi-million-token requests never hit intermediate gateway idle timeouts.
- **Deterministic Prefix Caching (`x-session-id` @ \$0.01/1M cached tokens)**: File ordering and commit serialization are strictly deterministic, hashed into a stable `x-session-id` header (`ga-<sha256>`).
- **Reasoning-Safe Output Budgeting**: Intentionally omits `max_tokens` (and never sends `max_completion_tokens`) so Savant's built-in reasoning tokens never truncate structured JSON output; supports `--reasoning low|medium|high|max`.
- **Strict Structured Outputs (`response_format: json_schema`)**: Enforces a typed forensic schema feeding directly into the self-contained HTML dashboard and SVG lineage graph.

---

## Quickstart

```bash
git clone https://github.com/arman1o1/git-archaeologist.git
cd git-archaeologist
pip install -e ".[dev]"
pytest

export SUBQ_API_KEY="your_subq_api_key"

# 1. Inspect how a repository packs into Savant's 4M window
git-archaeologist pack /path/to/any-repo --max-commits 1000

# 2. Run a full forensic audit + BM25 RAG blindspot benchmark + interactive HTML dashboard
git-archaeologist audit /path/to/any-repo \
  --max-commits 1000 \
  --reasoning low \
  --html-out archaeology_report.html \
  --json-out archaeology_report.json

# 3. Trace why a specific file or function exists across history (reuses cached prefix!)
git-archaeologist why /path/to/any-repo src/auth/middleware.py

# 4. Check historical blast radius of your current git diff
git-archaeologist blast /path/to/any-repo --ref main

# 5. Launch the interactive local web UI for cached follow-up queries
git-archaeologist serve /path/to/any-repo --port 8765
```

### Offline Demo Mode (No API Key Required)

```bash
git-archaeologist audit . --mock --html-out demo_report.html
```

---

## License

MIT
