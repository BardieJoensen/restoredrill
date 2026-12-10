"""Tester at sandkassen fjernes, også når noget går galt, og reglen om checks, der ikke kørte."""

from pathlib import Path

import pytest
from conftest import write_drill

from restoredrill.checks import FilesCheck
from restoredrill.config import load_drill
from restoredrill.results import RunResult
from restoredrill.runner import run_drill


def test_sandbox_is_removed_even_when_a_check_crashes(
    tmp_path: Path, backup_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(self: FilesCheck, sandbox: Path) -> None:
        raise RuntimeError("unexpected bug in a check")

    monkeypatch.setattr(FilesCheck, "run", crash)
    workdir = tmp_path / "work"
    workdir.mkdir()

    with pytest.raises(RuntimeError):
        run_drill(load_drill(write_drill(tmp_path)), workdir)

    assert list(workdir.iterdir()) == []


def test_a_run_without_steps_has_not_passed() -> None:
    result = RunResult(drill="demo", started_at="2026-12-10T12:00:00+00:00", seconds=0.0, steps=[])

    assert not result.passed
