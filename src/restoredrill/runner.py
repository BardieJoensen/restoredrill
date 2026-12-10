"""Kører én øvelse fra start til slut og returnerer resultatet.

Rækkefølgen er: lav en sandkasse, hent hver kilde ind i den, kør hvert check,
og fjern sandkassen igen. Hvert trin får målt sin tid, fordi "hvor længe tager
det at komme tilbage?" er en del af svaret.
"""

import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from restoredrill.checks import Check, FilesCheck
from restoredrill.config import DrillConfig
from restoredrill.results import RunResult, StepResult
from restoredrill.sources import LocalSource, Source, SourceError


def run_drill(config: DrillConfig, workdir: Path | None = None) -> RunResult:
    """Kør øvelsen beskrevet i `config`. Sandkassen laves i `workdir` (ellers systemets temp)."""
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    start = time.monotonic()
    steps: list[StepResult] = []

    # mkdtemp laver en ny mappe med et tilfældigt navn, som kun den nuværende bruger kan læse.
    sandbox = Path(tempfile.mkdtemp(prefix="restoredrill-", dir=workdir))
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
        shutil.rmtree(sandbox, ignore_errors=True)

    return RunResult(
        drill=config.name,
        started_at=started_at,
        seconds=time.monotonic() - start,
        steps=steps,
    )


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
