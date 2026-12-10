"""Tester sandkassen: den laves det rigtige sted og fjernes, også når noget går galt."""

from pathlib import Path

import pytest
from conftest import write_drill

from restoredrill import runner
from restoredrill.checks import CheckOutcome, FilesCheck
from restoredrill.config import load_drill
from restoredrill.results import RunResult
from restoredrill.runner import run_drill
from restoredrill.stack import Stack


def make_workdir(tmp_path: Path) -> Path:
    """Lav den mappe, sandkassen skal oprettes i."""
    workdir = tmp_path / "work"
    workdir.mkdir()
    return workdir


def test_sandbox_is_made_in_workdir_and_removed_even_when_a_check_crashes(
    tmp_path: Path, backup_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workdir = make_workdir(tmp_path)
    seen: list[Path] = []

    def crash(self: FilesCheck) -> CheckOutcome:
        seen.append(self.root.parent)  # checket kigger i <sandkasse>/<kildens navn>
        raise RuntimeError("unexpected bug in a check")

    monkeypatch.setattr(FilesCheck, "run", crash)

    with pytest.raises(RuntimeError):
        run_drill(load_drill(write_drill(tmp_path)), workdir)

    # Uden de to første linjer ville testen også bestå, hvis sandkassen aldrig blev lavet her.
    assert len(seen) == 1
    assert seen[0].parent == workdir
    assert list(workdir.iterdir()) == []


def test_sandbox_with_a_read_only_folder_is_still_removed(tmp_path: Path, backup_dir: Path) -> None:
    workdir = make_workdir(tmp_path)
    read_only = backup_dir / "db"
    read_only.chmod(0o555)  # kopien arver rettighederne, og i sådan en mappe kan intet slettes

    result = run_drill(load_drill(write_drill(tmp_path)), workdir)

    assert result.passed
    assert list(workdir.iterdir()) == []
    assert (read_only.stat().st_mode & 0o777) == 0o555  # backup'ens egne rettigheder er urørte


def test_a_sandbox_that_cannot_be_removed_fails_the_run(
    tmp_path: Path, backup_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(sandbox: Path, stack: Stack | None) -> bool:
        return False

    monkeypatch.setattr(runner, "_remove_sandbox", refuse)

    result = run_drill(load_drill(write_drill(tmp_path)), make_workdir(tmp_path))

    assert not result.passed
    assert (result.steps[-1].phase, result.steps[-1].passed) == ("cleanup", False)


def test_a_run_without_steps_has_not_passed() -> None:
    result = RunResult(drill="demo", started_at="2026-12-10T12:00:00+00:00", seconds=0.0, steps=[])

    assert not result.passed
