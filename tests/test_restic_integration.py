"""Tester restic-kilden mod et rigtigt restic og et rigtigt repository, lavet i testen."""

import hashlib
import os
import sqlite3
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import BACKUP_FILES

from restoredrill.cli import main

PASSWORD = "drill-test-password"


def restic(repository: Path, *arguments: str) -> None:
    """Kør restic på testens repository med testens adgangskode."""
    subprocess.run(
        ["restic", "-r", str(repository), "--no-cache", "--quiet", *arguments],
        env={**os.environ, "RESTIC_PASSWORD": PASSWORD},
        check=True,
        capture_output=True,
        timeout=120,
    )


@pytest.fixture
def repository(tmp_path: Path, backup_dir: Path) -> Iterator[Path]:
    """Lav et restic-repository med én snapshot af backup_dir, og gør det skrivebeskyttet.

    Skrivebeskyttet som et repository på en read-only mount: en øvelse, der prøver at skrive
    i backup'en (fx en låsefil), fejler så i stedet for at slippe igennem.
    """
    location = tmp_path / "repository"
    restic(location, "init")
    restic(location, "backup", "--host", "test", str(backup_dir))
    _set_writable(location, False)
    yield location
    _set_writable(location, True)  # så pytest kan slette testens mappe igen


def _set_writable(folder: Path, writable: bool) -> None:
    """Giv eller fjern skriveadgang til alle mapper i `folder` (filerne er allerede read-only)."""
    for path in [folder, *folder.rglob("*")]:
        if path.is_dir():
            mode = stat.S_IRWXU if writable else stat.S_IRUSR | stat.S_IXUSR
            path.chmod(mode)


def fingerprint(folder: Path) -> dict[str, str]:
    """En SHA-256 for hver fil i mappen, så en ændring i bare én byte kan ses."""
    return {
        str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def write_restic_drill(folder: Path, repository: Path, backup_dir: Path) -> Path:
    """Skriv en drill-fil, der gendanner backup_dir fra repository'et og tjekker filerne."""
    quoted = ", ".join(f'"{path}"' for path in BACKUP_FILES)
    drill_file = folder / "drill.toml"
    drill_file.write_text(
        f"""
name = "restic demo"

[[sources]]
name = "data"
kind = "restic"
repository = "{repository}"
password_env = "DRILL_TEST_PASSWORD"
path = "{backup_dir}"

[[checks]]
name = "important files"
kind = "files"
source = "data"
paths = [{quoted}]
"""
    )
    return drill_file


def run_cli(tmp_path: Path, drill_file: Path) -> int:
    """Kør `restoredrill run` med historik og sandkasse i testens egen mappe."""
    workdir = tmp_path / "work"
    workdir.mkdir(exist_ok=True)
    return main(
        ["run", str(drill_file), "--db", str(tmp_path / "history.db"), "--workdir", str(workdir)]
    )


@pytest.mark.integration
def test_restic_drill_passes_and_leaves_the_repository_unchanged(
    tmp_path: Path,
    backup_dir: Path,
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DRILL_TEST_PASSWORD", PASSWORD)
    before = fingerprint(repository)

    exit_code = run_cli(tmp_path, write_restic_drill(tmp_path, repository, backup_dir))

    output = capsys.readouterr()
    assert exit_code == 0, output.out + output.err
    assert fingerprint(repository) == before
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.integration
def test_a_wrong_password_fails_and_the_secret_is_nowhere(
    tmp_path: Path,
    backup_dir: Path,
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wrong = "wrong-password-that-must-not-leak"
    monkeypatch.setenv("DRILL_TEST_PASSWORD", wrong)

    exit_code = run_cli(tmp_path, write_restic_drill(tmp_path, repository, backup_dir))

    output = capsys.readouterr()
    assert exit_code == 1
    assert "wrong password" in output.out
    assert wrong not in output.out + output.err
    connection = sqlite3.connect(tmp_path / "history.db")
    messages = [row[0] for row in connection.execute("SELECT message FROM steps")]
    connection.close()
    assert not any(wrong in message for message in messages)
