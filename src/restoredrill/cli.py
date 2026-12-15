"""Kommandolinjen: læser argumenterne, kører øvelsen og viser resultatet.

Exit-koden er programmets svar til cron og scripts:
0 = øvelsen bestod, 1 = øvelsen fejlede, 2 = drill-filen eller argumenterne er forkerte,
3 = noget i omgivelserne mangler eller virker ikke (fx Docker, eller historikken kan ikke
skrives), 130 = øvelsen blev afbrudt med Ctrl+C, SIGTERM eller SIGHUP.
"""

import argparse
import signal
import sqlite3
import tempfile
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.table import Table

from restoredrill import notify
from restoredrill.config import ConfigError, load_drill
from restoredrill.demo import BREAKS, build_demo
from restoredrill.report import build_report
from restoredrill.results import STALE_AFTER_DAYS, RunResult
from restoredrill.runner import STOP_SIGNALS, Interrupted, SandboxError, run_drill
from restoredrill.sources import SourceSetupError
from restoredrill.stack import StackError
from restoredrill.store import Store, default_db_path

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_ENVIRONMENT = 3
EXIT_INTERRUPTED = 130  # 128 + 2 (nummeret på SIGINT): det, en shell selv melder efter Ctrl+C


def build_parser() -> argparse.ArgumentParser:
    """Beskriv kommandoerne og deres argumenter. argparse laver selv --help ud fra det."""
    parser = argparse.ArgumentParser(
        prog="restoredrill",
        description="Rehearse the recovery of a service from its backups, and keep the evidence.",
    )
    parser.add_argument(
        "--version", action="version", version=f"restoredrill {version('restoredrill')}"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    # Argumenter, som flere kommandoer deler. add_help=False, fordi hver kommando selv har -h.
    db_option = argparse.ArgumentParser(add_help=False)
    db_option.add_argument(
        "--db",
        type=Path,
        default=None,
        help="history database (default: $RESTOREDRILL_DB, else under ~/.local/share/restoredrill)",
    )
    drill_options = argparse.ArgumentParser(add_help=False, parents=[db_option])
    drill_options.add_argument(
        "--workdir",
        type=Path,
        default=None,
        help="existing folder outside the backups to create the sandbox in (default: system temp)",
    )

    run = commands.add_parser(
        "run", parents=[drill_options], help="run the drill described in a drill file"
    )
    run.add_argument("drill_file", type=Path, help="path to the drill file (TOML)")

    demo = commands.add_parser(
        "demo",
        parents=[drill_options],
        help="run a built-in drill on a small synthetic backup (needs Docker); "
        "stored in demo-history.db next to the history unless --db is given",
    )
    demo.add_argument(
        "--break",
        dest="break_part",  # `break` er et ord i Python og kan ikke være et attributnavn
        choices=list(BREAKS),
        default=None,
        help="damage the backup first: "
        + "; ".join(f"{name} = {text}" for name, text in BREAKS.items()),
    )

    validate = commands.add_parser("validate", help="check a drill file without running it")
    validate.add_argument("drill_file", type=Path, help="path to the drill file (TOML)")

    history = commands.add_parser("history", parents=[db_option], help="list the latest runs")
    history.add_argument("--drill", default=None, help="only runs of this drill")
    history.add_argument(
        "--limit", type=positive_int, default=20, help="how many runs (default: 20)"
    )

    report = commands.add_parser(
        "report", parents=[db_option], help="print the evidence report for one run (Markdown)"
    )
    report.add_argument("run_id", type=positive_int, help="the run's number, as `history` shows it")
    report.add_argument("--output", type=Path, default=None, help="write it to this file instead")

    status = commands.add_parser(
        "status",
        parents=[db_option],
        help="exit 1 if a drill's last run failed or it has not passed recently",
    )
    status.add_argument("--drill", default=None, help="only this drill")
    status.add_argument(
        "--max-age-days",
        type=positive_int,
        default=STALE_AFTER_DAYS,
        help=f"a drill must have passed within this many days (default: {STALE_AFTER_DAYS})",
    )
    return parser


# Nok til alt, vi tæller. Et større tal er en tastefejl, og SQLite og timedelta kan ikke
# regne med vilkårligt store tal: de gav en OverflowError.
LARGEST_NUMBER = 1_000_000


def positive_int(text: str) -> int:
    """Læs et helt tal fra 1 til LARGEST_NUMBER. argparse viser fejlen som en usage-fejl."""
    try:
        number = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a whole number") from None
    if not 1 <= number <= LARGEST_NUMBER:
        raise argparse.ArgumentTypeError(f"must be from 1 to {LARGEST_NUMBER}, got {number}")
    return number


def main(argv: list[str] | None = None) -> int:
    """Programmets indgang. Returnerer exit-koden; argv=None betyder "læs sys.argv"."""
    args = build_parser().parse_args(argv)
    # Ctrl+C (SIGINT) rejser KeyboardInterrupt i Python. SIGTERM (fra `kill` og systemd) og
    # SIGHUP (terminalen eller ssh-forbindelsen blev lukket) ville derimod slå programmet
    # ihjel på stedet, uden oprydning. Alle tre får her den samme behandling, så en øvelse
    # altid når at rydde op efter sig.
    for number in STOP_SIGNALS:
        signal.signal(number, signal.default_int_handler)
    try:
        if args.command == "run":
            return run_command(args.drill_file, args.db, args.workdir)
        if args.command == "demo":
            return demo_command(args.break_part, args.db, args.workdir)
        if args.command == "validate":
            return validate_command(args.drill_file)
        return read_command(args)  # history, report og status læser kun historikken
    except KeyboardInterrupt:
        # Afbrudt uden for selve øvelsen, fx mens resultatet blev gemt. Intet at rydde op.
        print_error("interrupted")
        return EXIT_INTERRUPTED


def run_command(drill_file: Path, db_path: Path | None, workdir: Path | None) -> int:
    """Kør én øvelse: valider, kør, vis resultatet og gem det i historikken."""
    output = Console()

    try:
        config = load_drill(drill_file)
        result = run_drill(config, workdir)
    except ConfigError as error:  # brugeren skal rette drill-filen eller et argument
        print_error(str(error))
        return EXIT_USAGE
    except (SandboxError, StackError, SourceSetupError) as error:
        # Maskinen skal rettes: rettigheder, en fuld disk, restic eller Docker mangler eller svarer
        # ikke, eller en miljøvariabel med en adgangskode er ikke sat.
        print_error(str(error))
        return EXIT_ENVIRONMENT
    except Interrupted as error:  # runner.py har ryddet op og siger i beskeden, hvordan det gik
        print_error(str(error))
        return EXIT_INTERRUPTED
    print_result(output, result)

    try:
        store = Store(db_path or default_db_path())
        try:
            run_id = store.save_run(result)
        finally:
            store.close()
    except (sqlite3.Error, OSError) as error:
        print_error(f"could not store the run in the history: {error}")
        return EXIT_ENVIRONMENT
    output.print(f"Stored as run {run_id}.")

    # Alarmen sendes først nu, hvor kørslen er gemt: en server, der hænger eller er nede,
    # kan så ikke koste beviset, og den ændrer ikke exit-koden.
    if config.notify is not None:
        warning = notify.send_alert(config.notify, result)
        if warning is not None:
            print_warning(warning)

    return EXIT_PASSED if result.passed else EXIT_FAILED


def demo_command(break_part: str | None, db_path: Path | None, workdir: Path | None) -> int:
    """Byg demoens backup i en midlertidig mappe, og kør den som en almindelig øvelse."""
    try:
        # Mappen og alt i den slettes igen, når `with`-blokken slutter, også efter en fejl.
        with tempfile.TemporaryDirectory(prefix="restoredrill-demo-") as folder:
            drill_file = build_demo(Path(folder), break_part)
            # Demoen har sin egen historik, så den aldrig står i `status` for de rigtige drills.
            demo_db = db_path or default_db_path().with_name("demo-history.db")
            return run_command(drill_file, demo_db, workdir)
    except OSError as error:  # fx en fuld disk eller en temp-mappe, der ikke kan skrives i
        print_error(f"the demo could not run: {error}")
        return EXIT_ENVIRONMENT


def validate_command(drill_file: Path) -> int:
    """Tjek drill-filen uden at køre noget. Til at prøve en ny fil, før cron får den."""
    try:
        config = load_drill(drill_file)
    except ConfigError as error:
        print_error(str(error))
        return EXIT_USAGE
    Console().print(
        f"{escape(str(drill_file))} is valid: {len(config.sources)} source(s), "
        f"{len(config.checks)} check(s)" + (", a stack" if config.stack is not None else ""),
        soft_wrap=True,
    )
    return EXIT_PASSED


def read_command(args: argparse.Namespace) -> int:
    """Kør `history`, `report` eller `status` på historikken, åbnet skrivebeskyttet."""
    path = args.db or default_db_path()
    try:
        exists = path.exists()
    except OSError as error:  # fx en mappe på vejen, vi ikke må læse
        print_error(f"cannot read the history {path}: {error.strerror}")
        return EXIT_ENVIRONMENT
    if not exists:
        # Ingen historik endnu er ikke en fejl, men det skal siges, og der oprettes ingen fil.
        Console().print(f"no drills in the history yet ({escape(str(path))})", soft_wrap=True)
        return EXIT_FAILED if args.command == "status" else EXIT_PASSED
    try:
        store = Store(path, read_only=True)
        try:
            if args.command == "history":
                return history_command(store, args.drill, args.limit)
            if args.command == "report":
                return report_command(store, args.run_id, args.output)
            return status_command(store, args.drill, args.max_age_days)
        finally:
            store.close()
    except sqlite3.Error as error:
        print_error(f"cannot read the history {path}: {error}")
        return EXIT_ENVIRONMENT


def history_command(store: Store, drill: str | None, limit: int) -> int:
    """Vis de seneste kørsler som en tabel, den nyeste øverst."""
    output = Console()
    runs = store.runs(limit, drill)
    if not runs:
        output.print(
            "no drills in the history yet" if drill is None else f"no runs of {escape(drill)}"
        )
        return EXIT_PASSED
    table = Table(title="Drill history")
    for column in ["Run", "Drill", "Started (UTC)", "Time", "Result", "Failed steps"]:
        table.add_column(column)
    for stored in runs:
        result = stored.result
        failed = [step.name for step in result.steps if not step.passed]
        table.add_row(
            str(stored.id),
            escape(result.drill),
            result.started_at[:19].replace("T", " "),
            f"{result.seconds:.1f} s",
            "[green]pass[/green]" if result.passed else "[red]fail[/red]",
            escape(", ".join(failed)),
        )
    output.print(table)
    return EXIT_PASSED


def report_command(store: Store, run_id: int, output_file: Path | None) -> int:
    """Skriv bevis-rapporten for én kørsel til terminalen eller til en fil."""
    stored = store.run(run_id)
    if stored is None:
        print_error(f"no run {run_id} in the history; `restoredrill history` lists the runs")
        return EXIT_USAGE
    text = build_report(stored)
    if output_file is None:
        print(text, end="")  # print og ikke Rich: Markdown-teksten skal ud, præcis som den er
        return EXIT_PASSED
    try:
        output_file.write_text(text, encoding="utf-8")  # Markdown er UTF-8, uanset maskinens sprog
    except OSError as error:
        print_error(f"cannot write {output_file}: {error.strerror}")
        return EXIT_ENVIRONMENT
    Console().print(
        f"Report for run {run_id} written to {escape(str(output_file))}.", soft_wrap=True
    )
    return EXIT_PASSED


def status_command(store: Store, drill: str | None, max_age_days: int) -> int:
    """Exit 0, hvis hver drill bestod sidst og har bestået inden for grænsen, ellers 1.

    Det er alarmen for "ingen har kørt øvelsen": cron kan køre `status` hver morgen.
    """
    output = Console()
    drills = [drill] if drill is not None else store.drills()
    if not drills:
        output.print("no drills in the history yet")
        return EXIT_FAILED
    limit = timedelta(days=max_age_days)
    problems: list[str] = []
    for name in drills:
        latest = store.runs(limit=1, drill=name)
        if not latest:
            problems.append(f"{name}: never ran")
            continue
        if not latest[0].result.passed:
            problems.append(f"{name}: the last run failed (run {latest[0].id})")
        last_pass = store.last_passed(name)
        if last_pass is None:
            problems.append(f"{name}: never passed")
            continue
        age = datetime.now(UTC) - datetime.fromisoformat(last_pass.result.started_at)
        if age > limit:
            problems.append(
                f"{name}: last passed {age.days} day(s) ago, limit {max_age_days} day(s)"
            )
    if problems:
        for problem in problems:
            output.print(f"[red]stale:[/red] {escape(problem)}", soft_wrap=True)
        return EXIT_FAILED
    output.print(
        f"[green]ok:[/green] {len(drills)} drill(s) fresh (passed within {max_age_days} day(s))"
    )
    return EXIT_PASSED


def print_warning(message: str) -> None:
    """Skriv en advarsel til stderr: noget gik galt, men det ændrer ikke resultatet."""
    Console(stderr=True).print(f"[yellow]warning:[/yellow] {escape(message)}", soft_wrap=True)


def print_error(message: str) -> None:
    """Skriv en fejlbesked til stderr, så den ikke blandes med resultatet på stdout.

    soft_wrap=True slår Rich's linjeombrydning fra. Ellers bliver en lang sti delt
    over to linjer, når output går til en logfil, og så kan man ikke kopiere den.
    """
    Console(stderr=True).print(f"[red]error:[/red] {escape(message)}", soft_wrap=True)


def print_result(output: Console, result: RunResult) -> None:
    """Vis hvert trin som en række i en tabel og det samlede resultat nedenunder."""
    table = Table(title=f"Drill: {escape(result.drill)}")
    table.add_column("Phase")
    table.add_column("Step")
    table.add_column("Result")
    table.add_column("Time", justify="right")
    # fold: en lang besked brydes over flere linjer i stedet for at blive klippet af med "…".
    table.add_column("Details", overflow="fold")
    for step in result.steps:
        mark = "[green]pass[/green]" if step.passed else "[red]fail[/red]"
        # escape() gør, at tekst med [kantede parenteser] vises, som den er,
        # i stedet for at Rich læser den som farvekoder.
        table.add_row(
            step.phase,
            escape(f"{step.name} ({step.kind})"),
            mark,
            f"{step.seconds:.2f} s",
            escape(step.message),
        )
    output.print(table)
    verdict = "[bold green]PASS[/bold green]" if result.passed else "[bold red]FAIL[/bold red]"
    output.print(f"{verdict} in {result.seconds:.2f} s")
