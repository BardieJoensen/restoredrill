"""Tester den lokale kilde: den kopierer backup'en og rører den ikke."""

from pathlib import Path

import pytest

from restoredrill.config import LocalSourceConfig
from restoredrill.sources import LocalSource, SourceError


def make_source(path: Path) -> LocalSource:
    """Byg en lokal kilde ved navn "data", der peger på `path`."""
    return LocalSource(LocalSourceConfig(name="data", kind="local", path=path))


def test_fetch_copies_the_whole_tree(tmp_path: Path, backup_dir: Path) -> None:
    target = tmp_path / "sandbox" / "data"
    target.parent.mkdir()

    make_source(backup_dir).fetch(target)

    assert (target / "notes.txt").read_text() == "content of notes.txt\n"
    assert (target / "db" / "app.sqlite").is_file()


def test_fetch_leaves_the_backup_as_it_was(tmp_path: Path, backup_dir: Path) -> None:
    before = sorted(path.relative_to(backup_dir) for path in backup_dir.rglob("*"))
    target = tmp_path / "sandbox"

    make_source(backup_dir).fetch(target)

    after = sorted(path.relative_to(backup_dir) for path in backup_dir.rglob("*"))
    assert after == before


def test_fetch_reports_a_file_it_may_not_read(tmp_path: Path, backup_dir: Path) -> None:
    secret = backup_dir / "notes.txt"
    secret.chmod(0o000)  # ingen må læse filen, heller ikke os

    with pytest.raises(SourceError, match="could not copy 1 item.*Permission denied"):
        make_source(backup_dir).fetch(tmp_path / "target")


def test_fetch_reports_a_missing_backup_folder(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="not found"):
        make_source(tmp_path / "gone").fetch(tmp_path / "target")
