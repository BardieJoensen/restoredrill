"""Tester rclone-kilden med det rigtige rclone mod en remote, testen selv laver.

Remoten er af typen "local" (en mappe) og bliver sat op med miljøvariabler
(RCLONE_CONFIG_<NAVN>_TYPE), så testen ikke rører brugerens egen rclone.conf.
"""

import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest
from conftest import BACKUP_FILES

from restoredrill.cli import main

pytestmark = pytest.mark.integration


def fingerprint(folder: Path) -> dict[str, str]:
    """SHA-256 af hver fil i mappen, så selv én ændret byte kan ses."""
    return {
        str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def write_rclone_drill(folder: Path, remote: str) -> Path:
    """En drill-fil med én rclone-kilde og et files-check på backup'ens filer."""
    quoted = ", ".join(f'"{name}"' for name in BACKUP_FILES)
    drill_file = folder / "drill.toml"
    drill_file.write_text(
        f'name = "from rclone"\n\n[[sources]]\nname = "data"\nkind = "rclone"\n'
        f'remote = "{remote}"\n\n[[checks]]\nname = "important files"\nkind = "files"\n'
        f'source = "data"\npaths = [{quoted}]\n'
    )
    return drill_file


def fetch_message(tmp_path: Path) -> str:
    """Hente-trinnets besked, som den står i historikken (tabellen i terminalen ombryder den)."""
    connection = sqlite3.connect(tmp_path / "history.db")
    [(message,)] = connection.execute("SELECT message FROM steps WHERE phase = 'fetch'").fetchall()
    connection.close()
    return message


def run_cli(tmp_path: Path, drill_file: Path) -> int:
    workdir = tmp_path / "work"
    workdir.mkdir(exist_ok=True)
    return main(
        ["run", str(drill_file), "--db", str(tmp_path / "history.db"), "--workdir", str(workdir)]
    )


@pytest.fixture
def drilltest_remote(monkeypatch: pytest.MonkeyPatch) -> str:
    """En rclone-remote ved navn "drilltest", der peger på mapper på maskinen."""
    assert shutil.which("rclone") is not None, "rclone must be installed for this test"
    monkeypatch.setenv("RCLONE_CONFIG_DRILLTEST_TYPE", "local")
    return "drilltest"


def test_a_drill_from_an_rclone_remote_passes_and_leaves_the_remote_unchanged(
    tmp_path: Path, backup_dir: Path, drilltest_remote: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = fingerprint(backup_dir)
    drill_file = write_rclone_drill(tmp_path, f"{drilltest_remote}:{backup_dir}")

    exit_code = run_cli(tmp_path, drill_file)

    assert exit_code == 0, capsys.readouterr().out
    assert fingerprint(backup_dir) == before
    assert list((tmp_path / "work").iterdir()) == []


def test_a_path_missing_on_the_remote_fails_the_fetch_with_a_message(
    tmp_path: Path, drilltest_remote: str, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = write_rclone_drill(tmp_path, f"{drilltest_remote}:{tmp_path / 'not-there'}")

    exit_code = run_cli(tmp_path, drill_file)

    assert exit_code == 1
    assert "directory not found" in fetch_message(tmp_path)  # rclones grund, ikke kun stien
    assert "Traceback" not in capsys.readouterr().out


def test_a_remote_that_is_not_configured_fails_the_fetch_with_a_message(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = write_rclone_drill(tmp_path, f"nosuchremote:{backup_dir}")

    exit_code = run_cli(tmp_path, drill_file)

    assert exit_code == 1
    assert "didn't find section in config file" in fetch_message(tmp_path)


@pytest.mark.parametrize("through_alias", [False, True], ids=["local remote", "alias remote"])
def test_a_work_folder_inside_a_local_remote_is_refused_before_anything_is_created(
    tmp_path: Path,
    backup_dir: Path,
    drilltest_remote: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    through_alias: bool,
) -> None:
    remote = f"{drilltest_remote}:{backup_dir}"
    if through_alias:
        # En alias-remote skjuler mappen i sit navn; rclone ved stadig, hvor den peger hen.
        monkeypatch.setenv("RCLONE_CONFIG_DRILLALIAS_TYPE", "alias")
        monkeypatch.setenv("RCLONE_CONFIG_DRILLALIAS_REMOTE", remote)
        remote = "drillalias:"
    work = backup_dir / "work"
    work.mkdir()
    before = fingerprint(backup_dir)

    exit_code = main(
        [
            "run",
            str(write_rclone_drill(tmp_path, remote)),
            "--db",
            str(tmp_path / "history.db"),
            "--workdir",
            str(work),
        ]
    )

    assert exit_code == 2
    assert "is inside the backup of source 'data'" in capsys.readouterr().err
    assert list(work.iterdir()) == []  # ikke engang en tom sandkasse i backup'en
    assert fingerprint(backup_dir) == before
