"""Kører én øvelse fra start til slut og returnerer resultatet.

Rækkefølgen er: lav en sandkasse, hent hver kilde ind i den, kør de checks, der kigger på
filerne, start tjenestens stak og kør de checks, der spørger den, og fjern til sidst stakken
og sandkassen igen. Hvert trin får målt sin tid, fordi "hvor længe tager det at komme
tilbage?" er en del af svaret.
"""

import shutil
import signal
import stat
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from restoredrill.checks import Check, ExecCheck, FilesCheck, HashCheck, HttpCheck, SqliteCheck
from restoredrill.config import (
    ConfigError,
    DrillConfig,
    ExecCheckConfig,
    FilesCheckConfig,
    HashCheckConfig,
    HttpCheckConfig,
    LocalSourceConfig,
    ResticSourceConfig,
    SqliteCheckConfig,
    restic_folder,
)
from restoredrill.results import RunResult, StepResult
from restoredrill.sources import Source, SourceError, make_source, rclone_folder
from restoredrill.stack import Stack, StackError, check_engine

# Signalerne, der beder programmet stoppe: Ctrl+C, `kill`/systemd, og en terminal eller
# ssh-forbindelse, der bliver lukket.
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class SandboxError(Exception):
    """Sandkassen kunne ikke oprettes, fx fordi mappen ikke kan skrives i."""


class Interrupted(Exception):
    """Øvelsen blev afbrudt af et af STOP_SIGNALS. Beskeden siger, om oprydningen lykkedes."""


def run_drill(config: DrillConfig, workdir: Path | None = None) -> RunResult:
    """Kør øvelsen beskrevet i `config`. Sandkassen laves i `workdir` (ellers systemets temp).

    Skal kaldes fra programmets hovedtråd, fordi oprydningen styrer signaler (se _clean_up).
    """
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    start = time.monotonic()
    steps: list[StepResult] = []
    interrupted = False

    sandbox = _make_sandbox(config, workdir)
    stack = Stack(config.stack, sandbox) if config.stack is not None else None
    # Listen er skrevet med forældreklassen som type: resten af koden kender kun Source
    # og er ligeglad med, hvilken underklasse der ligger i listen. Det samme gælder Check.
    sources: list[Source] = [make_source(item) for item in config.sources]
    try:
        # Før noget hentes: en maskine eller en Compose-fil, der ikke dur, skal afvises,
        # inden der er brugt tid på at gendanne.
        for source in sources:
            source.check_ready()
        if stack is not None:
            check_engine()
            stack.validate()
        if _fetch_all(sources, sandbox, steps):
            _check_all(_file_checks(config, sandbox), steps)
            if stack is not None and _start_stack(stack, steps):
                _check_all(_stack_checks(config, stack), steps)
    except KeyboardInterrupt:
        # Et af STOP_SIGNALS (se cli.py). Der ryddes op som efter enhver anden øvelse,
        # og først bagefter bliver afbrydelsen meldt videre.
        interrupted = True
    finally:
        # finally kører uanset hvad: bestået, fejlet, afbrudt eller en uventet fejl.
        # Gendannet data kan være følsomt og må ikke blive liggende.
        cleanup = _clean_up(sandbox, stack)

    # Oprydningen er selv trin: kunne stakken eller sandkassen ikke fjernes, er øvelsen ikke
    # bestået, og det står i historikken i stedet for at ske i stilhed.
    steps += cleanup
    if interrupted:
        raise Interrupted(_interrupt_message(cleanup))
    return RunResult(
        drill=config.name,
        started_at=started_at,
        seconds=time.monotonic() - start,
        steps=steps,
    )


def _file_checks(config: DrillConfig, sandbox: Path) -> list[Check]:
    """Lav de checks, der kigger på filerne i sandkassen."""
    checks: list[Check] = []
    for item in config.checks:
        if isinstance(item, FilesCheckConfig):
            checks.append(FilesCheck(item, sandbox))
        elif isinstance(item, HashCheckConfig):
            checks.append(HashCheck(item, sandbox))
        elif isinstance(item, SqliteCheckConfig):
            checks.append(SqliteCheck(item, sandbox))
    return checks


def _stack_checks(config: DrillConfig, stack: Stack) -> list[Check]:
    """Lav de checks, der spørger den kørende tjeneste.

    load_drill() har allerede afvist en drill-fil, der har sådan et check uden en [stack].
    """
    checks: list[Check] = []
    for item in config.checks:
        if isinstance(item, HttpCheckConfig):
            checks.append(HttpCheck(item, stack))
        elif isinstance(item, ExecCheckConfig):
            checks.append(ExecCheck(item, stack))
    return checks


def _start_stack(stack: Stack, steps: list[StepResult]) -> bool:
    """Start stakken som et trin. Returnér False, hvis den ikke blev klar.

    Uden en kørende stak er der ingen at spørge, så dens checks bliver ikke kørt, og
    kørslen er fejlet, fordi starttrinnet står som fejlet.
    """
    # Reglerne tjekkes igen nu, hvor data er hentet: et link i backup'en kan føre et mount
    # ud af sandkassen, og det kan først ses, når data ligger der.
    stack.validate()
    step = _stack_step("check", "stack", stack.up)
    steps.append(step)
    return step.passed


def _stack_step(phase: str, name: str, action: Callable[[], str]) -> StepResult:
    """Kør én handling på stakken (fx `stack.up` eller `stack.down`), og lav den til et trin.

    `action` er selve metoden, givet videre uden parenteser, så den først bliver kaldt her,
    hvor tiden måles, og en StackError bliver til et fejlet trin.
    """
    step_start = time.monotonic()
    try:
        message = action()
        passed = True
    except StackError as error:
        message = str(error)
        passed = False
    return StepResult(
        phase=phase,
        name=name,
        kind="compose",
        passed=passed,
        message=message,
        seconds=time.monotonic() - step_start,
    )


def _clean_up(sandbox: Path, stack: Stack | None) -> list[StepResult]:
    """Riv stakken ned, fjern sandkassen, slet de byggede images, og returnér det som trin.

    Mens der ryddes op, bliver STOP_SIGNALS ignoreret. Ellers kunne et utålmodigt ekstra
    Ctrl+C stoppe oprydningen halvvejs og efterlade containere og gendannet data.
    Bagefter gælder de gamle signal-indstillinger igen.
    """
    # signal.signal() returnerer den indstilling, der gjaldt før, så den kan sættes tilbage.
    old_handlers = [signal.signal(number, signal.SIG_IGN) for number in STOP_SIGNALS]
    try:
        steps: list[StepResult] = []
        if stack is not None and stack.started:
            steps.append(_stack_step("cleanup", "stack", stack.down))
        step_start = time.monotonic()
        removed = _remove_sandbox(sandbox, stack)
        steps.append(
            StepResult(
                phase="cleanup",
                name="sandbox",
                kind="sandbox",
                passed=removed,
                message="sandbox removed" if removed else f"could not remove {sandbox}",
                seconds=time.monotonic() - step_start,
            )
        )
        # De byggede images til sidst: take_back_sandbox kan have brug for dem til `chown`.
        if stack is not None and stack.started and stack.built_images:
            steps.append(_stack_step("cleanup", "images", stack.remove_images))
        return steps
    finally:
        for number, handler in zip(STOP_SIGNALS, old_handlers, strict=True):
            signal.signal(number, handler)


def _interrupt_message(cleanup: list[StepResult]) -> str:
    """Beskeden til brugeren efter en afbrydelse: blev der ryddet op, eller hvad ligger tilbage?"""
    failed = [step.message for step in cleanup if not step.passed]
    if failed:
        return "interrupted, and the cleanup failed: " + "; ".join(failed)
    return "interrupted; everything the drill created has been removed"


def _make_sandbox(config: DrillConfig, workdir: Path | None) -> Path:
    """Lav en ny, tom mappe til øvelsen, og nægt at lave den inde i en backup.

    Tjekket sker, før noget bliver oprettet: selv en tom mappe inde i backup'en
    ville være en ændring af den, og reglen er, at backup'en aldrig røres.
    """
    parent = workdir if workdir is not None else Path(tempfile.gettempdir())
    if not parent.is_dir():
        raise ConfigError(f"work folder {parent} is not an existing folder")
    for name, folder in _backup_folders(config):
        if parent.resolve().is_relative_to(folder):
            raise ConfigError(
                f"work folder {parent} is inside the backup of source '{name}' "
                f"({folder}); choose a folder outside it"
            )
    try:
        # mkdtemp laver en mappe med et tilfældigt navn, som kun den nuværende bruger kan læse.
        return Path(tempfile.mkdtemp(prefix="restoredrill-", dir=parent))
    except OSError as error:
        raise SandboxError(f"cannot create a sandbox in {parent}: {error.strerror}") from error


def _backup_folders(config: DrillConfig) -> list[tuple[str, Path]]:
    """Kildernes navne og de mapper på maskinen, deres backup ligger i.

    Et restic-repository eller en rclone-remote på en anden maskine (fx sftp:…) har ingen
    mappe her og er ikke med. Hvor en rclone-remote peger hen, ved kun rclone (se rclone_folder).
    """
    folders: list[tuple[str, Path]] = []
    for source in config.sources:
        if isinstance(source, LocalSourceConfig):
            folders.append((source.name, source.path))
            continue
        if isinstance(source, ResticSourceConfig):
            folder = restic_folder(source.repository)  # load_drill() har gjort stien absolut
        else:
            folder = rclone_folder(source.remote)
        if folder is not None:
            folders.append((source.name, folder))
    return folders


def _remove_sandbox(sandbox: Path, stack: Stack | None) -> bool:
    """Slet sandkassen med alt indhold. Returnerer True, hvis den er væk bagefter."""
    _unlock_folders(sandbox)
    shutil.rmtree(sandbox, ignore_errors=True)
    if sandbox.exists() and stack is not None:
        # Noget blev liggende. Med en stak er det typisk filer, en container har skrevet som
        # root. Docker giver os dem tilbage, og så prøver vi én gang til.
        stack.take_back_sandbox()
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


def _check_all(checks: list[Check], steps: list[StepResult]) -> None:
    """Kør alle checks, også efter et fejlet, så rapporten viser alt, der er galt, på én gang."""
    for check in checks:
        step_start = time.monotonic()
        outcome = check.run()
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
