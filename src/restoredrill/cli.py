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
from importlib.metadata import version
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.table import Table

from restoredrill.config import ConfigError, load_drill
from restoredrill.demo import BREAKS, build_demo
from restoredrill.results import RunResult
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

    # Argumenter, som både `run` og `demo` har. add_help=False, fordi hver kommando selv har -h.
    drill_options = argparse.ArgumentParser(add_help=False)
    drill_options.add_argument(
        "--db",
        type=Path,
        default=None,
        help="history database (default: $RESTOREDRILL_DB, else under ~/.local/share/restoredrill)",
    )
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
    return parser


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
        if args.command == "demo":
            return demo_command(args.break_part, args.db, args.workdir)
        return run_command(args.drill_file, args.db, args.workdir)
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
        run_id = store.save_run(result)
        store.close()
    except (sqlite3.Error, OSError) as error:
        print_error(f"could not store the run in the history: {error}")
        return EXIT_ENVIRONMENT
    output.print(f"Stored as run {run_id}.")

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
        print_error(f"cannot build the demo backup: {error}")
        return EXIT_ENVIRONMENT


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
