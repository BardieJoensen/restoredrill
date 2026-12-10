"""Tester files-checket alene, uden kommandolinje og historik."""

from pathlib import Path

from restoredrill.checks import FilesCheck
from restoredrill.config import FilesCheckConfig


def make_check(paths: list[str]) -> FilesCheck:
    """Byg et files-check for kilden "data" med de givne stier."""
    return FilesCheck(FilesCheckConfig(name="files", kind="files", source="data", paths=paths))


def test_passes_when_every_file_is_there(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").write_text("a")

    outcome = make_check(["a.txt"]).run(tmp_path)

    assert outcome.passed
    assert "1" in outcome.message


def test_fails_and_names_every_missing_file(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").write_text("a")

    outcome = make_check(["a.txt", "b.txt", "c/d.txt"]).run(tmp_path)

    assert not outcome.passed
    assert "b.txt" in outcome.message
    assert "c/d.txt" in outcome.message
    assert "a.txt" not in outcome.message


def test_a_folder_does_not_count_as_a_file(tmp_path: Path) -> None:
    (tmp_path / "data" / "db").mkdir(parents=True)

    outcome = make_check(["db"]).run(tmp_path)

    assert not outcome.passed
