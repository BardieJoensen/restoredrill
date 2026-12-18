"""Fælles hjælpere til testene: en lille falsk backup og en drill-fil, der peger på den."""

from pathlib import Path

import pytest

# De filer, den falske backup indeholder, relativt til backup-mappen.
BACKUP_FILES = ["notes.txt", "db/app.sqlite"]


@pytest.fixture(autouse=True)
def default_terminal_width(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fjern COLUMNS og LINES, så tabellen altid har Rich's standardbredde (80) i testene.

    Rich læser de to variabler, når output ikke er en terminal. Er de sat i den skal, testene
    køres fra, ombrydes tabellens tekst et andet sted, og en test, der leder efter en sætning
    i output, kan ikke finde den.
    """
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.delenv("LINES", raising=False)


@pytest.fixture
def backup_dir(tmp_path: Path) -> Path:
    """Lav en mappe, der ligner en backup, med to små filer i."""
    backup = tmp_path / "backup"
    for name in BACKUP_FILES:
        file = backup / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"content of {name}\n")
    return backup


def write_drill(folder: Path, source_path: str = "backup", paths: list[str] | None = None) -> Path:
    """Skriv en drill-fil i `folder` og returnér stien til den.

    `paths` er de filer, files-checket kræver. Uden argument kræves de filer, backup'en har.
    """
    if paths is None:
        paths = BACKUP_FILES
    quoted = ", ".join(f'"{path}"' for path in paths)
    drill_file = folder / "drill.toml"
    drill_file.write_text(
        f"""
name = "demo"

[[sources]]
name = "data"
kind = "local"
path = "{source_path}"

[[checks]]
name = "important files"
kind = "files"
source = "data"
paths = [{quoted}]
"""
    )
    return drill_file


def write_stack_drill(folder: Path, compose: str, checks: str, timeout: int = 60) -> Path:
    """Skriv en Compose-fil og en drill-fil med en [stack], der peger på den.

    `checks` er TOML-teksten for øvelsens checks, og `timeout` er sekunderne, stakken
    har til at blive klar.
    """
    (folder / "compose.yml").write_text(compose)
    drill_file = folder / "drill.toml"
    drill_file.write_text(
        f"""
name = "demo"

[[sources]]
name = "data"
kind = "local"
path = "backup"

[stack]
compose_file = "compose.yml"
timeout_seconds = {timeout}

{checks}
"""
    )
    return drill_file
