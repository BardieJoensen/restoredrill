"""Kører én øvelse fra start til slut og returnerer resultatet.

Rækkefølgen er: lav en sandkasse, hent hver kilde ind i den, kør hvert check,
og fjern sandkassen igen. Hvert trin får målt sin tid, fordi "hvor længe tager
det at komme tilbage?" er en del af svaret.
"""

import shutil
import stat
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from restoredrill.checks import Check, FilesCheck
from restoredrill.config import ConfigError, DrillConfig
from restoredrill.results import RunResult, StepResult
from restoredrill.sources import LocalSource, Source, SourceError


class SandboxError(Exception):
    """Sandkassen kunne ikke oprettes, fx fordi mappen ikke kan skrives i."""


def run_drill(config: DrillConfig, workdir: Path | None = None) -> RunResult:
    """Kør øvelsen beskrevet i `config`. Sandkassen laves i `workdir` (ellers systemets temp)."""
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    start = time.monotonic()
    steps: list[StepResult] = []

    sandbox = _make_sandbox(config, workdir)
    try:
        # Listerne er skrevet med forældreklassen som type: resten af koden kender kun
        # Source og Check og er ligeglad med, hvilken underklasse der ligger i listen.
        sources: list[Source] = [LocalSource(item) for item in config.sources]
        checks: list[Check] = [FilesCheck(item) for item in config.checks]
        if _fetch_all(sources, sandbox, steps):
            _check_all(checks, sandbox, steps)
    finally:
        # finally kører uanset hvad: bestået, fejlet, Ctrl+C eller en uventet fejl.
        # Gendannet data kan være følsomt og må ikke blive liggende.
        cleanup_start = time.monotonic()
        removed = _remove_sandbox(sandbox)

    # Oprydningen er selv et trin: kunne sandkassen ikke fjernes, er øvelsen ikke bestået,
    # og det står i historikken i stedet for at ske i stilhed.
    steps.append(
        StepResult(
            phase="cleanup",
            name="sandbox",
            kind="sandbox",
            passed=removed,
            message="sandbox removed" if removed else f"could not remove {sandbox}",
            seconds=time.monotonic() - cleanup_start,
        )
    )
    return RunResult(
        drill=config.name,
        started_at=started_at,
        seconds=time.monotonic() - start,
        steps=steps,
    )


def _make_sandbox(config: DrillConfig, workdir: Path | None) -> Path:
    """Lav en ny, tom mappe til øvelsen, og nægt at lave den inde i en backup.

    Tjekket sker, før noget bliver oprettet: selv en tom mappe inde i backup'en
    ville være en ændring af den, og reglen er, at backup'en aldrig røres.
    """
    parent = workdir if workdir is not None else Path(tempfile.gettempdir())
    if not parent.is_dir():
        raise ConfigError(f"work folder {parent} is not an existing folder")
    for source in config.sources:
        if parent.resolve().is_relative_to(source.path):
            raise ConfigError(
                f"work folder {parent} is inside the backup of source '{source.name}' "
                f"({source.path}); choose a folder outside it"
            )
    try:
        # mkdtemp laver en mappe med et tilfældigt navn, som kun den nuværende bruger kan læse.
        return Path(tempfile.mkdtemp(prefix="restoredrill-", dir=parent))
    except OSError as error:
        raise SandboxError(f"cannot create a sandbox in {parent}: {error.strerror}") from error


def _remove_sandbox(sandbox: Path) -> bool:
    """Slet sandkassen med alt indhold. Returnerer True, hvis den er væk bagefter."""
    _unlock_folders(sandbox)
    shutil.rmtree(sandbox, ignore_errors=True)
    return not sandbox.exists()


def _unlock_folders(folder: Path) -> None:
    """Giv os selv fuld adgang til mappen og alle mapper under den.

    En backup kan indeholde skrivebeskyttede mapper, og kopien arver rettighederne.
    I en skrivebeskyttet mappe kan man ikke slette noget, så uden dette ville
    sandkassen blive liggende. Funktionen kalder sig selv for hver undermappe.
    """
    try:
        folder.chmod(stat.S_IRWXU)  # læse, skrive og åbne for ejeren (0o700)
        entries = list(folder.iterdir())
    except OSError:
        return  # rmtree prøver alligevel, og _remove_sandbox tjekker resultatet
    for entry in entries:
        # Et link til en mappe springes over: chmod ville ramme det, linket peger på,
        # og det kan ligge uden for sandkassen.
        if entry.is_dir() and not entry.is_symlink():
            _unlock_folders(entry)


def _fetch_all(sources: list[Source], sandbox: Path, steps: list[StepResult]) -> bool:
    """Hent hver kilde ind i sin egen mappe i sandkassen. Returnér False ved den første fejl.

    Når en kilde ikke kan hentes, giver det ingen mening at køre checks på det, der mangler,
    så vi stopper. Kørslen er så fejlet, fordi hentetrinnet står som fejlet.
    """
    for source in sources:
        step_start = time.monotonic()
        try:
            message = source.fetch(sandbox / source.name)
            passed = True
        except SourceError as error:
            message = str(error)
            passed = False
        steps.append(
            StepResult(
                phase="fetch",
                name=source.name,
                kind=source.kind,
                passed=passed,
                message=message,
                seconds=time.monotonic() - step_start,
            )
        )
        if not passed:
            return False
    return True


def _check_all(checks: list[Check], sandbox: Path, steps: list[StepResult]) -> None:
    """Kør alle checks, også efter et fejlet, så rapporten viser alt, der er galt, på én gang."""
    for check in checks:
        step_start = time.monotonic()
        outcome = check.run(sandbox)
        steps.append(
            StepResult(
                phase="check",
                name=check.name,
                kind=check.kind,
                passed=outcome.passed,
                message=outcome.message,
                seconds=time.monotonic() - step_start,
            )
        )
