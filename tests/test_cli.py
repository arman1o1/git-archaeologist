"""End-to-end CLI tests for pack, audit, why, and blast commands."""

from __future__ import annotations

import json
from pathlib import Path

from git_archaeologist.cli import main
from tests.test_packer import _init_sample_repo


def test_cli_pack_audit_why_blast_end_to_end(tmp_path: Path, capsys) -> None:
    repo = _init_sample_repo(tmp_path)

    # 1. pack
    rc = main(["pack", str(repo)])
    assert rc == 0
    out = capsys.readouterr().out
    meta = json.loads(out)
    assert meta["included_files_count"] == 2
    assert meta["included_commits_count"] == 3

    # 2. audit --mock
    html_out = tmp_path / "audit.html"
    json_out = tmp_path / "audit.json"
    rc = main(
        [
            "audit",
            str(repo),
            "--mock",
            "--html-out",
            str(html_out),
            "--json-out",
            str(json_out),
        ]
    )
    assert rc == 0
    assert html_out.exists()
    assert json_out.exists()
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["mode"] == "audit"
    assert len(data["findings"]) >= 2

    # 3. why --mock
    why_html = tmp_path / "why.html"
    rc = main(["why", str(repo), "src/security.py", "--mock", "--html-out", str(why_html)])
    assert rc == 0
    assert why_html.exists()

    # 4. blast --mock
    blast_html = tmp_path / "blast.html"
    rc = main(["blast", str(repo), "--mock", "--html-out", str(blast_html)])
    assert rc == 0
    assert blast_html.exists()
