"""Tester historikken: en kørsel gemmes med sine trin og overlever, at filen åbnes igen."""

import sqlite3
from pathlib import Path

import pytest

from restoredrill.results import RunResult, StepResult
from restoredrill.store import Store


def make_result(passed: bool) -> RunResult:
    """Byg en kørsel med ét hentetrin og ét check, som består eller fejler."""
    return RunResult(
        drill="demo",
        started_at="2026-12-10T12:00:00+00:00",
        seconds=1.5,
        steps=[
            StepResult(
                phase="fetch", name="data", kind="local", passed=True, message="ok", seconds=1.0
            ),
            StepResult(
                phase="check", name="files", kind="files", passed=passed, message="m", seconds=0.5
            ),
        ],
    )


def test_save_run_stores_the_run_and_its_steps(tmp_path: Path) -> None:
    store = Store(tmp_path / "history.db")

    run_id = store.save_run(make_result(passed=False))
    store.close()

    connection = sqlite3.connect(tmp_path / "history.db")
    assert connection.execute(
        "SELECT id, drill, started_at, seconds, passed FROM runs"
    ).fetchall() == [(run_id, "demo", "2026-12-10T12:00:00+00:00", 1.5, 0)]
    assert connection.execute(
        "SELECT run_id, position, phase, name, kind, passed FROM steps ORDER BY position"
    ).fetchall() == [
        (run_id, 0, "fetch", "data", "local", 1),
        (run_id, 1, "check", "files", "files", 0),
    ]
    connection.close()


def test_history_survives_reopening_and_ids_increase(tmp_path: Path) -> None:
    first_store = Store(tmp_path / "history.db")
    first_id = first_store.save_run(make_result(passed=True))
    first_store.close()

    second_store = Store(tmp_path / "history.db")
    second_id = second_store.save_run(make_result(passed=True))
    second_store.close()

    assert second_id == first_id + 1


def test_store_refuses_a_history_file_in_another_format(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "history.db")
    connection.execute("PRAGMA user_version = 99")  # som om en nyere udgave havde lavet filen
    connection.close()

    with pytest.raises(sqlite3.DatabaseError, match="format 99"):
        Store(tmp_path / "history.db")


def test_store_creates_the_folder_for_the_database(tmp_path: Path) -> None:
    store = Store(tmp_path / "deep" / "down" / "history.db")
    store.close()

    assert (tmp_path / "deep" / "down" / "history.db").is_file()
