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
        # runner.py lægger hver kilde i en mappe med kildens navn.
        root = (sandbox / self.source).resolve()
        problems: list[str] = []
        for path in self.paths:
            problem = _file_problem(root, path)
            if problem is not None:
                problems.append(f"{path}: {problem}")
        if problems:
            return CheckOutcome(passed=False, message="; ".join(problems))
        return CheckOutcome(passed=True, message=f"all {len(self.paths)} files present")


def _file_problem(root: Path, path: str) -> str | None:
    """Returnér hvad der er galt med filen `path` under `root`, eller None, hvis den er i orden.

    resolve() følger symbolske links til den rigtige fil. En backup kan indeholde et link,
    der peger ud af det gendannede data, fx til /etc/hostname. Den fil findes på maskinen,
    men den kom ikke fra backup'en, så den må ikke tælle som bevis.
    """
    try:
        real_file = (root / path).resolve()
        if not real_file.is_relative_to(root):
            return "is a link that points outside the restored data"
        if not real_file.is_file():
            return "missing"
    except (OSError, RuntimeError) as error:
        # OSError: fx et filnavn, systemet ikke kan håndtere. RuntimeError: links i ring.
        return f"cannot be examined ({error})"
    return None
