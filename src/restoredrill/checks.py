"""Checks: de spørgsmål, vi stiller til det gendannede data.

Hver slags check er en underklasse af Check med sin egen run(). Et check svarer
med et CheckOutcome og rejser ikke en fejl, når data er forkert: forkert data er
et resultat, ikke et nedbrud.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from restoredrill.config import FilesCheckConfig


@dataclass
class CheckOutcome:
    """Svaret fra ét check: bestået eller ej, og en besked, der forklarer hvorfor."""

    passed: bool
    message: str


class Check(ABC):
    """Fælles forælder for alle checks."""

    def __init__(self, name: str, kind: str) -> None:
        self.name = name
        self.kind = kind

    @abstractmethod
    def run(self, sandbox: Path) -> CheckOutcome:
        """Undersøg det gendannede data i `sandbox`, og returnér resultatet."""


class FilesCheck(Check):
    """Tjekker, at bestemte filer findes i det, der blev hentet fra én kilde."""

    def __init__(self, config: FilesCheckConfig) -> None:
        super().__init__(config.name, config.kind)
        self.source = config.source
        self.paths = config.paths

    def run(self, sandbox: Path) -> CheckOutcome:
        root = sandbox / self.source  # runner.py lægger hver kilde i en mappe med kildens navn
        missing = [path for path in self.paths if not (root / path).is_file()]
        if missing:
            return CheckOutcome(passed=False, message="missing: " + ", ".join(missing))
        return CheckOutcome(passed=True, message=f"all {len(self.paths)} files present")
