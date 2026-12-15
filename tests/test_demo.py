"""Tester `restoredrill demo`: den indbyggede øvelse, der kører på Linux med Docker."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from restoredrill.cli import main


def run_demo(tmp_path: Path, *arguments: str) -> int:
    """Kør `restoredrill demo` med historik og sandkasse i testens egen mappe."""
    workdir = tmp_path / "work"
    workdir.mkdir(exist_ok=True)
    return main(
        ["demo", *arguments, "--db", str(tmp_path / "history.db"), "--workdir", str(workdir)]
    )


@pytest.mark.integration
def test_demo_passes_without_restic_installed(tmp_path: Path) -> None:
    # En PATH med kun docker: demoen må ikke kræve restic eller noget andet.
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    docker = shutil.which("docker")
    assert docker is not None
    (bin_folder / "docker").symlink_to(docker)
    command = Path(sys.executable).parent / "restoredrill"

    completed = subprocess.run(
        [str(command), "demo", "--db", str(tmp_path / "history.db")],
        env={"PATH": str(bin_folder), "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=300,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "PASS" in completed.stdout


@pytest.mark.integration
def test_demo_with_the_database_removed_fails_and_names_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run_demo(tmp_path, "--break", "database")

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "notes.sqlite: missing" in output
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.integration
def test_demo_with_a_changed_file_fails_its_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run_demo(tmp_path, "--break", "file")

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "SHA-256" in output
