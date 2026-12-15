"""Hver fejl, en bruger kan lave eller møde, giver en exit-kode og en besked, aldrig en traceback.

Testen kører den installerede kommando, som en bruger gør det, med en PATH, testen selv
bestemmer: en mappe med falske `docker`- og `restic`-programmer, eller uden dem. Så kan
"Docker kører ikke" og "restic mangler" testes uden at røre maskinens rigtige Docker.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from conftest import write_drill, write_stack_drill

COMMAND = Path(sys.executable).parent / "restoredrill"
CHECK = '[[checks]]\nname = "front page"\nkind = "http"\nservice = "web"\n'


@dataclass
class Case:
    """Én fejl: hvordan den laves, og hvad brugeren skal se."""

    name: str
    arguments: Callable[[Path], list[str]]  # laver filerne i testens mappe og giver argumenterne
    exit_code: int
    message: str  # skal stå i fejl-outputtet


def fake_program(folder: Path, name: str, script: str) -> None:
    """Læg et lille shell-script ved navn `name` i `folder`, som PATH peger på."""
    program = folder / "bin" / name
    program.parent.mkdir(exist_ok=True)
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)


def docker_that_answers(compose_error: str = "") -> str:
    """Et falsk docker: Docker Engine svarer, og `compose config` fejler med `compose_error`."""
    return (
        'if [ "$1" = info ]; then echo "Ubuntu 24.04"; exit 0; fi\n'
        f'echo "{compose_error}" >&2\nexit 15'
    )


def with_db(folder: Path, *arguments: str) -> list[str]:
    """Argumenterne med en historik i testens egen mappe, aldrig brugerens rigtige."""
    return [*arguments, "--db", str(folder / "history.db")]


def malformed_toml(folder: Path) -> list[str]:
    (folder / "drill.toml").write_text('name = "demo"\n[[sources]\n')
    return with_db(folder, "run", str(folder / "drill.toml"))


def unknown_key(folder: Path) -> list[str]:
    drill_file = write_drill(folder)
    drill_file.write_text('colour = "red"\n' + drill_file.read_text())
    return with_db(folder, "run", str(drill_file))


def missing_drill_file(folder: Path) -> list[str]:
    return with_db(folder, "run", str(folder / "no-such-drill.toml"))


def drill_file_is_a_folder(folder: Path) -> list[str]:
    (folder / "drill.toml").mkdir()
    return ["validate", str(folder / "drill.toml")]


def docker_not_running(folder: Path) -> list[str]:
    fake_program(
        folder,
        "docker",
        'echo "Cannot connect to the Docker daemon at unix:///var/run/docker.sock." >&2\nexit 1',
    )
    return with_db(folder, "run", str(write_stack_drill(folder, "services: {}\n", CHECK)))


def docker_missing(folder: Path) -> list[str]:
    return with_db(folder, "run", str(write_stack_drill(folder, "services: {}\n", CHECK)))


def invalid_compose_file(folder: Path) -> list[str]:
    fake_program(folder, "docker", docker_that_answers("yaml: line 2: did not find expected key"))
    return with_db(folder, "run", str(write_stack_drill(folder, "services: [\n", CHECK)))


def restic_missing(folder: Path) -> list[str]:
    drill_file = folder / "drill.toml"
    drill_file.write_text(
        'name = "nextcloud"\n\n[[sources]]\nname = "data"\nkind = "restic"\n'
        'repository = "/srv/restic"\npassword_env = "RESTIC_TEST_PASSWORD"\n\n'
        '[[checks]]\nname = "files"\nkind = "files"\nsource = "data"\npaths = ["a.txt"]\n'
    )
    return with_db(folder, "run", str(drill_file))


def rclone_missing(folder: Path) -> list[str]:
    drill_file = folder / "drill.toml"
    drill_file.write_text(
        'name = "nas"\n\n[[sources]]\nname = "data"\nkind = "rclone"\nremote = "nas:backups"\n\n'
        '[[checks]]\nname = "files"\nkind = "files"\nsource = "data"\npaths = ["a.txt"]\n'
    )
    return with_db(folder, "run", str(drill_file))


def unwritable_work_folder(folder: Path) -> list[str]:
    # root må skrive overalt, så kun en almindelig bruger kan prøve en mappe uden skriveret.
    assert os.geteuid() != 0, "run the tests as a normal user, not as root"
    work = folder / "work"
    work.mkdir()
    work.chmod(0o500)  # må læses, men ikke skrives i
    return [*with_db(folder, "run", str(write_drill(folder))), "--workdir", str(work)]


def corrupt_history(folder: Path) -> list[str]:
    (folder / "history.db").write_text("this is not a database\n" * 100)
    return with_db(folder, "history")


def run_into_corrupt_history(folder: Path) -> list[str]:
    (folder / "history.db").write_text("this is not a database\n" * 100)
    return with_db(folder, "run", str(write_drill(folder)))


def unknown_run(folder: Path) -> list[str]:
    run_drill = subprocess.run(
        [str(COMMAND), *with_db(folder, "run", str(write_drill(folder)))],
        capture_output=True,
        timeout=60,
    )
    assert run_drill.returncode == 0
    return with_db(folder, "report", "999")


def limit_that_is_not_a_number(folder: Path) -> list[str]:
    return with_db(folder, "history", "--limit", "ten")


def unknown_command(folder: Path) -> list[str]:
    return ["restore-everything"]


def run_number_too_large(folder: Path) -> list[str]:
    return with_db(folder, "report", "99999999999999999999")


def limit_too_large(folder: Path) -> list[str]:
    return with_db(folder, "history", "--limit", "99999999999999999999")


def max_age_too_large(folder: Path) -> list[str]:
    return with_db(folder, "status", "--max-age-days", "99999999999")


# Beskeden er programmets egne ord, ikke en sti, testen selv har givet, så den kun passer,
# når fejlen er den rigtige.
CASES = [
    Case("malformed TOML", malformed_toml, 2, "is not valid TOML"),
    Case("unknown key", unknown_key, 2, "colour"),
    Case("missing drill file", missing_drill_file, 2, "No such file"),
    Case("drill file is a folder", drill_file_is_a_folder, 2, "Is a directory"),
    Case("Docker not running", docker_not_running, 3, "Docker does not answer"),
    Case("Docker missing", docker_missing, 3, "cannot run docker"),
    Case("invalid compose file", invalid_compose_file, 2, "is not valid: yaml"),
    Case("restic missing", restic_missing, 3, "restic is not installed"),
    Case("rclone missing", rclone_missing, 3, "rclone is not installed"),
    Case("unwritable work folder", unwritable_work_folder, 3, "cannot create a sandbox"),
    Case("corrupt history database", corrupt_history, 3, "cannot read the history"),
    Case("run into a corrupt history", run_into_corrupt_history, 3, "could not store the run"),
    Case("report of an unknown run", unknown_run, 2, "no run 999 in the history"),
    Case("--limit that is not a number", limit_that_is_not_a_number, 2, "is not a whole number"),
    Case("unknown command", unknown_command, 2, "invalid choice"),
    Case("run number too large", run_number_too_large, 2, "must be from 1 to"),
    Case("--limit too large", limit_too_large, 2, "must be from 1 to"),
    Case("--max-age-days too large", max_age_too_large, 2, "must be from 1 to"),
]


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_every_user_error_gives_an_exit_code_and_a_message_but_no_traceback(
    tmp_path: Path, backup_dir: Path, case: Case
) -> None:
    arguments = case.arguments(tmp_path)
    environment = {
        "PATH": str(tmp_path / "bin"),  # kun de falske programmer, testen har lagt der
        "HOME": str(tmp_path),  # så intet kan nå brugerens rigtige historik
        "RESTIC_TEST_PASSWORD": "not-a-real-password",
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }

    completed = subprocess.run(
        [str(COMMAND), *arguments],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )

    output = completed.stdout + completed.stderr
    assert "Traceback" not in output
    assert completed.returncode == case.exit_code, output
    assert case.message in completed.stderr, completed.stderr
