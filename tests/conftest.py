"""Fælles hjælpere til testene: en lille falsk backup og en drill-fil, der peger på den."""

from pathlib import Path

import pytest

# De filer, den falske backup indeholder, relativt til backup-mappen.
BACKUP_FILES = ["notes.txt", "db/app.sqlite"]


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
