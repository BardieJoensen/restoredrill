"""Checks: de spørgsmål, vi stiller til det gendannede data.

Hver slags check er en underklasse af Check med sin egen run(). Et check svarer
med et CheckOutcome og rejser ikke en fejl, når data er forkert: forkert data er
et resultat, ikke et nedbrud.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import httpx

from restoredrill.config import ExecCheckConfig, FilesCheckConfig, HttpCheckConfig
from restoredrill.stack import Stack, StackError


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
    def run(self) -> CheckOutcome:
        """Stil spørgsmålet, og returnér svaret.

        Det, checket skal bruge (sandkassen eller stakken), får det i sin konstruktør,
        så alle checks kan køres på samme måde.
        """


class FilesCheck(Check):
    """Tjekker, at bestemte filer findes i det, der blev hentet fra én kilde."""

    def __init__(self, config: FilesCheckConfig, sandbox: Path) -> None:
        super().__init__(config.name, config.kind)
        # runner.py lægger hver kilde i en mappe med kildens navn.
        self.root = sandbox / config.source
        self.paths = config.paths

    def run(self) -> CheckOutcome:
        """Bestået, hvis alle stierne findes som filer inde i det gendannede data."""
        root = self.root.resolve()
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


class HttpCheck(Check):
    """Spørger en tjeneste i stakken over HTTP og tjekker status og eventuelt indholdet.

    Der bliver ikke prøvet igen: det er Compose-filens healthcheck, der siger, hvornår
    tjenesten er klar, og `up --wait` har ventet på det.
    """

    def __init__(self, config: HttpCheckConfig, stack: Stack) -> None:
        super().__init__(config.name, config.kind)
        self.stack = stack
        self.service = config.service
        self.port = config.port
        self.path = config.path
        self.expect_status = config.expect_status
        self.contains = config.contains
        self.timeout = config.timeout_seconds

    def run(self) -> CheckOutcome:
        """Bestået, hvis tjenesten svarer med den forventede status og den forventede tekst."""
        try:
            # Containerens egen adresse på stakkens lukkede netværk: ingen port åbnes på maskinen.
            url = f"http://{self.stack.address(self.service)}:{self.port}{self.path}"
            # trust_env=False: brug ikke maskinens proxy-indstillinger. Adressen findes kun her.
            response = httpx.get(url, timeout=self.timeout, trust_env=False)
        except (StackError, httpx.HTTPError, httpx.InvalidURL) as error:
            # HTTPError: ingen forbindelse eller intet svar i tide. InvalidURL: fx et linjeskift
            # i `path`. Begge dele er et svar på checket og ikke et nedbrud.
            return CheckOutcome(passed=False, message=f"no answer from {self.service}: {error}")
        if response.status_code != self.expect_status:
            message = f"status {response.status_code}, expected {self.expect_status}"
            return CheckOutcome(passed=False, message=message)
        if self.contains is not None and self.contains not in response.text:
            message = f"status {response.status_code}, but the answer lacks '{self.contains}'"
            return CheckOutcome(passed=False, message=message)
        return CheckOutcome(passed=True, message=f"status {response.status_code} from {url}")


class ExecCheck(Check):
    """Kører en kommando inde i en af stakkens containere og sammenligner det, den skriver."""

    def __init__(self, config: ExecCheckConfig, stack: Stack) -> None:
        super().__init__(config.name, config.kind)
        self.stack = stack
        self.service = config.service
        self.command = config.command
        self.expect_stdout = config.expect_stdout
        self.timeout = config.timeout_seconds

    def run(self) -> CheckOutcome:
        """Bestået, hvis kommandoen slutter med exit-kode 0 og skriver det forventede."""
        try:
            finished = self.stack.exec(self.service, self.command, self.timeout)
        except StackError as error:
            return CheckOutcome(passed=False, message=str(error))
        # strip(): linjeskiftet til sidst i outputtet skal ikke afgøre sagen.
        output = finished.stdout.strip()
        if finished.exit_code != 0:
            # En kommando, der fejlede, har ikke svaret, uanset hvad den nåede at skrive.
            details = finished.stderr.strip() or output
            message = f"exit code {finished.exit_code}: {_shorten(details)}"
            return CheckOutcome(passed=False, message=message)
        if self.expect_stdout is not None and output != self.expect_stdout.strip():
            message = f"expected output '{self.expect_stdout.strip()}', got '{_shorten(output)}'"
            return CheckOutcome(passed=False, message=message)
        return CheckOutcome(passed=True, message=f"exit code 0, output '{_shorten(output)}'")


def _shorten(text: str) -> str:
    """Klip en lang tekst af, så en besked i tabellen og historikken ikke fylder en hel skærm."""
    if len(text) <= 200:
        return text
    return text[:200] + "..."
