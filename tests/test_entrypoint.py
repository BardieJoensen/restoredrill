"""Tester den installerede kommando, sådan som en bruger starter den fra terminalen."""

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import write_drill


@pytest.mark.integration
def test_installed_command_runs_a_drill(tmp_path: Path, backup_dir: Path) -> None:
    # Kommandoen ligger ved siden af den Python, der kører testen (i .venv/bin).
    command = Path(sys.executable).parent / "restoredrill"
    drill_file = write_drill(tmp_path)

    completed = subprocess.run(
        [str(command), "run", str(drill_file), "--db", str(tmp_path / "history.db")],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert completed.returncode == 0, completed.stderr
    assert "PASS" in completed.stdout
