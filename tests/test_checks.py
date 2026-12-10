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


def test_a_link_out_of_the_restored_data_does_not_count(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("this file is on the machine, but it did not come from the backup")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "notes.txt").symlink_to(outside)

    outcome = make_check(["notes.txt"]).run(tmp_path)

    assert not outcome.passed
    assert "outside the restored data" in outcome.message


def test_a_link_through_a_folder_out_of_the_restored_data_does_not_count(tmp_path: Path) -> None:
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "settings.ini").write_text("x")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "config").symlink_to(tmp_path / "elsewhere")

    outcome = make_check(["config/settings.ini"]).run(tmp_path)

    assert not outcome.passed


def test_a_link_inside_the_restored_data_is_fine(tmp_path: Path) -> None:
    (tmp_path / "data" / "v2").mkdir(parents=True)
    (tmp_path / "data" / "v2" / "app.db").write_text("x")
    (tmp_path / "data" / "current").symlink_to("v2")  # relativt link, som mange apps bruger

    outcome = make_check(["current/app.db"]).run(tmp_path)

    assert outcome.passed


def test_a_path_the_system_cannot_handle_fails_instead_of_crashing(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "loop").symlink_to("loop")  # et link, der peger på sig selv

    outcome = make_check(["x" * 300, "loop"]).run(tmp_path)  # 300 tegn er over grænsen på 255

    assert not outcome.passed
