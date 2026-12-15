"""Tester det, der læser historikken: `history`, `report` og `status`, og Store's læsemetoder."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from restoredrill.cli import main
from restoredrill.report import build_report
from restoredrill.results import RunResult, StepResult
from restoredrill.store import Store

EXPECTED_REPORT = Path(__file__).parent / "expected_report.md"


def make_result(drill: str, started_at: str, passed: bool, message: str = "m") -> RunResult:
    """Byg en kørsel med ét trin i hver fase. Checket består eller fejler."""
    return RunResult(
        drill=drill,
        started_at=started_at,
        seconds=4.25,
        steps=[
            StepResult("fetch", "data", "restic", True, "restored 3 file(s)", 2.5),
            StepResult("check", "files | db", "files", passed, message, 0.75),
            StepResult("cleanup", "sandbox", "sandbox", True, "sandbox removed", 1.0),
        ],
    )


def ago(days: float) -> str:
    """Et tidspunkt `days` dage før nu, i samme form som runner.py gemmer det."""
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")


def fill_history(db: Path, results: list[RunResult]) -> list[int]:
    """Gem kørslerne i historikken og returnér deres id'er."""
    store = Store(db)
    ids = [store.save_run(result) for result in results]
    store.close()
    return ids


def test_store_reads_a_run_back_with_its_steps(tmp_path: Path) -> None:
    result = make_result("demo", "2026-12-15T10:00:00+00:00", passed=False)
    [run_id] = fill_history(tmp_path / "h.db", [result])

    store = Store(tmp_path / "h.db", read_only=True)
    stored = store.run(run_id)
    missing = store.run(run_id + 1)
    store.close()

    assert stored is not None
    assert stored.id == run_id
    assert stored.result == result
    assert missing is None


def test_store_lists_runs_newest_first_and_filters_by_drill(tmp_path: Path) -> None:
    fill_history(
        tmp_path / "h.db",
        [
            make_result("a", "2026-12-13T10:00:00+00:00", True),
            make_result("b", "2026-12-14T10:00:00+00:00", True),
            make_result("a", "2026-12-15T10:00:00+00:00", False),
        ],
    )

    store = Store(tmp_path / "h.db", read_only=True)
    every = [(run.result.drill, run.result.started_at[:10]) for run in store.runs(limit=10)]
    only_a = [run.result.started_at[:10] for run in store.runs(limit=10, drill="a")]
    newest = [run.result.drill for run in store.runs(limit=1)]
    store.close()

    assert every == [("a", "2026-12-15"), ("b", "2026-12-14"), ("a", "2026-12-13")]
    assert only_a == ["2026-12-15", "2026-12-13"]
    assert newest == ["a"]


def test_a_read_only_store_does_not_create_a_file(tmp_path: Path) -> None:
    with pytest.raises(sqlite3.OperationalError):
        Store(tmp_path / "missing.db", read_only=True)

    assert not (tmp_path / "missing.db").exists()


def test_report_matches_the_stored_example(tmp_path: Path) -> None:
    result = make_result("nextcloud", "2026-12-15T03:00:00+00:00", False, "a.txt: missing")
    [run_id] = fill_history(tmp_path / "h.db", [result])
    store = Store(tmp_path / "h.db", read_only=True)
    stored = store.run(run_id)
    store.close()
    assert stored is not None

    assert build_report(stored) == EXPECTED_REPORT.read_text()


def run_cli(tmp_path: Path, *arguments: str) -> int:
    """Kør en læsekommando på testens egen historik."""
    return main([*arguments, "--db", str(tmp_path / "h.db")])


def test_history_shows_the_runs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fill_history(tmp_path / "h.db", [make_result("nextcloud", ago(1), False)])

    exit_code = run_cli(tmp_path, "history")

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "nextcloud" in output
    assert "fail" in output


def test_history_on_an_empty_history_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run_cli(tmp_path, "history")

    assert exit_code == 0
    assert "no drills" in capsys.readouterr().out
    assert not (tmp_path / "h.db").exists()  # at læse må ikke oprette historikken


def test_report_of_an_unknown_run_gives_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fill_history(tmp_path / "h.db", [make_result("nextcloud", ago(1), True)])

    exit_code = run_cli(tmp_path, "report", "99")

    assert exit_code == 2
    assert "no run 99" in capsys.readouterr().err


def test_report_can_be_written_to_a_file(tmp_path: Path) -> None:
    [run_id] = fill_history(tmp_path / "h.db", [make_result("nextcloud", ago(1), True)])

    exit_code = run_cli(tmp_path, "report", str(run_id), "--output", str(tmp_path / "r.md"))

    assert exit_code == 0
    assert (tmp_path / "r.md").read_text().startswith("# Drill report: nextcloud")


def test_status_is_0_when_every_drill_passed_recently(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fill_history(
        tmp_path / "h.db",
        [make_result("a", ago(2), True), make_result("b", ago(1), True)],
    )

    exit_code = run_cli(tmp_path, "status", "--max-age-days", "7")

    assert exit_code == 0
    assert "2 drill(s) fresh" in capsys.readouterr().out


def test_status_is_1_when_a_drill_has_not_passed_within_its_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fill_history(
        tmp_path / "h.db",
        [make_result("old", ago(10), True), make_result("new", ago(1), True)],
    )

    exit_code = run_cli(tmp_path, "status", "--max-age-days", "7")

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "old: last passed 10 day(s) ago" in output


def test_status_is_1_when_the_last_run_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fill_history(
        tmp_path / "h.db",
        [make_result("a", ago(2), True), make_result("a", ago(1), False)],
    )

    exit_code = run_cli(tmp_path, "status")

    assert exit_code == 1
    assert "a: the last run failed" in capsys.readouterr().out


def test_status_is_1_on_an_empty_history(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run_cli(tmp_path, "status")

    assert exit_code == 1
    assert "no drills" in capsys.readouterr().out


def test_status_of_a_drill_that_never_ran_is_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fill_history(tmp_path / "h.db", [make_result("a", ago(1), True)])

    exit_code = run_cli(tmp_path, "status", "--drill", "nextcloud")

    assert exit_code == 1
    assert "nextcloud: never ran" in capsys.readouterr().out


def test_a_history_file_in_another_format_gives_exit_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "h.db").write_text("not a database at all")

    exit_code = run_cli(tmp_path, "history")

    captured = capsys.readouterr()
    assert exit_code == 3
    assert "Traceback" not in captured.err


def test_a_report_file_is_utf8_and_keeps_every_row_on_one_line(tmp_path: Path) -> None:
    result = make_result("øvelse", ago(1), False, "første linje\randen linje\ntredje")
    [run_id] = fill_history(tmp_path / "h.db", [result])

    run_cli(tmp_path, "report", str(run_id), "--output", str(tmp_path / "r.md"))

    text = (tmp_path / "r.md").read_bytes().decode("utf-8")
    assert "# Drill report: øvelse" in text
    assert "første linje anden linje tredje" in text


def test_history_of_a_drill_name_with_brackets_prints_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fill_history(tmp_path / "h.db", [make_result("a", ago(1), True)])

    exit_code = run_cli(tmp_path, "history", "--drill", "[/x]")

    assert exit_code == 0
    assert "no runs of [/x]" in capsys.readouterr().out


def test_a_history_in_a_folder_we_may_not_open_gives_exit_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        exit_code = main(["history", "--db", str(locked / "h.db")])
    finally:
        locked.chmod(0o700)

    assert exit_code == 3
    assert "Traceback" not in capsys.readouterr().err
