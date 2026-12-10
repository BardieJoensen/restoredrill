"""Kilder: de steder, en backup kan hentes fra.

Hver slags kilde er en underklasse af Source med sin egen fetch(). Resten af
programmet kalder kun fetch() og behøver ikke vide, hvilken slags kilde det er.
Indtil videre findes kun LocalSource; restic kommer som den næste underklasse.
"""

import shutil
from abc import ABC, abstractmethod
from pathlib import Path

from restoredrill.config import LocalSourceConfig


class SourceError(Exception):
    """Backup'en kunne ikke hentes. Beskeden vises som trinnets resultat."""


class Source(ABC):
    """Fælles forælder for alle kilder. ABC gør, at den ikke selv kan oprettes."""

    def __init__(self, name: str, kind: str) -> None:
        self.name = name
        self.kind = kind

    @abstractmethod
    def fetch(self, target: Path) -> str:
        """Hent backup'en ind i mappen `target`, og returnér en kort besked om, hvad der skete.

        Må aldrig ændre noget i selve backup'en. Rejser SourceError, hvis det mislykkes.
        """


class LocalSource(Source):
    """En backup, der ligger som en mappe på maskinen. Den kopieres ind i sandkassen."""

    def __init__(self, config: LocalSourceConfig) -> None:
        super().__init__(config.name, config.kind)
        self.path = config.path

    def fetch(self, target: Path) -> str:
        if not self.path.is_dir():
            raise SourceError(f"backup folder not found: {self.path}")
        if target.resolve().is_relative_to(self.path.resolve()):
            # Ellers ville vi skrive i backup'en og kopiere kopien ind i sig selv.
            raise SourceError(f"target {target} is inside the backup folder {self.path}")
        try:
            # symlinks=True kopierer et link som et link i stedet for at følge det ud af backup'en.
            shutil.copytree(self.path, target, symlinks=True)
        except OSError as error:
            raise SourceError(f"could not copy {self.path}: {error}") from error
        file_count = sum(1 for path in target.rglob("*") if path.is_file())
        return f"copied {file_count} files from {self.path}"
