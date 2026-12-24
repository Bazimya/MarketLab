"""On the server there is no git: the deployed REVISION file is recorded as the code version."""

from __future__ import annotations

from pathlib import Path

from marketlab.research.registry import git_state


def test_revision_file_is_used_without_git(tmp_path: Path) -> None:
    assert git_state(tmp_path) == (None, None)
    (tmp_path / "REVISION").write_text("93c25dd\n")
    assert git_state(tmp_path) == ("93c25dd", False)
    (tmp_path / "REVISION").write_text("93c25dd-uncommitted\n")
    assert git_state(tmp_path) == ("93c25dd", True)
