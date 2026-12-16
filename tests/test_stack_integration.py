"""Tester staks-øvelser mod den rigtige Docker: tjenesten svarer, og intet bliver liggende.

Hver test slutter med at spørge Docker selv, om der er noget tilbage. Det er hele pointen
med sikkerhedsreglerne, så testen stoler ikke på programmets egen oprydningsbesked.
"""

import signal
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import write_stack_drill

from restoredrill.cli import main

pytestmark = pytest.mark.integration

# Det, hver slags ting i Docker hedder i kommandoen, der viser dem og den, der fjerner dem.
DOCKER_THINGS = {
    "container": (["ps", "--all"], ["rm", "--force", "--volumes"]),
    "network": (["network", "ls"], ["network", "rm"]),
    "volume": (["volume", "ls"], ["volume", "rm"]),
    "image": (["image", "ls"], ["image", "rm", "--force"]),
}

HEALTHCHECK = """
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1/notes.txt"]
      interval: 1s
      retries: 30
"""

CLOSED_NETWORK = """
networks:
  default:
    internal: true
"""

# En webserver oven på det gendannede data. Den har et volume med navn og et uden, så
# oprydningen har begge slags at fjerne.
WEB = f"""
services:
  web:
    image: busybox:1.37
    command: ["httpd", "-f", "-p", "80", "-h", "/www"]
    volumes:
      - ${{RESTOREDRILL_SANDBOX}}/data:/www
      - scratch:/scratch
      - /unnamed
{HEALTHCHECK}
volumes:
  scratch: {{}}
{CLOSED_NETWORK}
"""

# En tjeneste, der aldrig bliver klar: dens healthcheck fejler altid.
NEVER_HEALTHY = f"""
services:
  web:
    image: busybox:1.37
    command: ["sleep", "600"]
    volumes:
      - scratch:/scratch
    healthcheck:
      test: ["CMD", "false"]
      interval: 1s
      retries: 600
volumes:
  scratch: {{}}
{CLOSED_NETWORK}
"""

HTTP_CHECK = """
[[checks]]
name = "notes are served"
kind = "http"
service = "web"
path = "/notes.txt"
contains = "content of notes.txt"
"""


def docker_list(kind: str) -> list[str]:
    """Navnene på alt af én slags i Docker, som begynder med restoredrill-."""
    list_command, _ = DOCKER_THINGS[kind]
    name_filter = "reference=restoredrill-*" if kind == "image" else "name=restoredrill-"
    completed = subprocess.run(
        ["docker", *list_command, "--quiet", "--filter", name_filter],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return [f"{kind} {line}" for line in completed.stdout.split()]


def all_volumes() -> list[str]:
    """Alle volumes på maskinen. Et volume uden navn hedder noget tilfældigt, så alle tælles."""
    completed = subprocess.run(
        ["docker", "volume", "ls", "--quiet"],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return sorted(completed.stdout.split())


def docker_leftovers() -> list[str]:
    """Alt, en staks-øvelse kan have efterladt i Docker."""
    found: list[str] = []
    for kind in DOCKER_THINGS:
        found += docker_list(kind)
    return found


@pytest.fixture(autouse=True)
def clean_docker() -> Iterator[None]:
    """Kræv et rent udgangspunkt, og fjern bagefter det, en fejlet test har efterladt.

    Uden oprydningen ville én test, der lækker, få alle de næste til at fejle, også i den
    næste kørsel af porten.
    """
    assert docker_leftovers() == [], "remove these before running the tests"
    yield
    for kind, (_, remove_command) in DOCKER_THINGS.items():
        for item in docker_list(kind):
            name = item.removeprefix(f"{kind} ")
            subprocess.run(["docker", *remove_command, name], capture_output=True, timeout=60)


def run_cli(tmp_path: Path, drill_file: Path) -> int:
    """Kør `restoredrill run` med historik og sandkasse i testens egen mappe."""
    workdir = tmp_path / "work"
    workdir.mkdir(exist_ok=True)
    return main(
        ["run", str(drill_file), "--db", str(tmp_path / "history.db"), "--workdir", str(workdir)]
    )


def start_cli(tmp_path: Path, drill_file: Path) -> subprocess.Popen[str]:
    """Start den installerede kommando som sit eget program, så den kan få et signal."""
    workdir = tmp_path / "work"
    workdir.mkdir()
    command = Path(sys.executable).parent / "restoredrill"
    return subprocess.Popen(
        [str(command), "run", str(drill_file)]
        + ["--db", str(tmp_path / "history.db"), "--workdir", str(workdir)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def wait_for_container(process: subprocess.Popen[str], state: str) -> None:
    """Vent, til øvelsens container findes i den givne tilstand (fx health=healthy)."""
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError(f"the drill ended early: {process.communicate()}")
        completed = subprocess.run(
            ["docker", "ps", "--quiet", "--filter", "name=restoredrill-", "--filter", state],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if completed.stdout.strip() != "":
            return
        time.sleep(0.2)
    process.kill()
    raise AssertionError("the container of the drill never showed up")


def stored_steps(tmp_path: Path) -> list[tuple[str, str, int]]:
    """Trinnene i historikken, læst direkte med SQL."""
    connection = sqlite3.connect(tmp_path / "history.db")
    steps = connection.execute("SELECT phase, name, passed FROM steps ORDER BY position").fetchall()
    connection.close()
    return steps


def assert_nothing_is_left(tmp_path: Path) -> None:
    """Hverken Docker eller arbejdsmappen må indeholde noget fra øvelsen."""
    assert docker_leftovers() == []
    assert list((tmp_path / "work").iterdir()) == []


def test_stack_on_restored_data_passes_http_and_exec_checks(tmp_path: Path) -> None:
    # Eksemplet fra README'en: en webserver oven på en lokal backup.
    example = Path(__file__).parent.parent / "examples" / "stack" / "drill.toml"

    exit_code = run_cli(tmp_path, example)

    assert exit_code == 0
    assert stored_steps(tmp_path) == [
        ("fetch", "site", 1),
        ("check", "files arrived", 1),
        ("check", "stack", 1),
        ("check", "front page", 1),
        ("check", "page count", 1),
        ("cleanup", "stack", 1),
        ("cleanup", "sandbox", 1),
    ]
    assert_nothing_is_left(tmp_path)


def test_nothing_is_left_after_a_failed_check(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    checks = """
[[checks]]
name = "a page that is not in the backup"
kind = "http"
service = "web"
path = "/missing.txt"

[[checks]]
name = "wrong content"
kind = "exec"
service = "web"
command = ["cat", "/www/notes.txt"]
expect_stdout = "something else"
"""
    volumes_before = all_volumes()

    exit_code = run_cli(tmp_path, write_stack_drill(tmp_path, WEB, checks))

    assert exit_code == 1
    assert all_volumes() == volumes_before  # heller ikke et volume uden navn er blevet tilbage
    output = capsys.readouterr().out
    assert "status 404" in output
    assert "content of notes.txt" in output  # det, kommandoen faktisk skrev
    assert stored_steps(tmp_path) == [
        ("fetch", "data", 1),
        ("check", "stack", 1),
        ("check", "a page that is not in the backup", 0),
        ("check", "wrong content", 0),
        ("cleanup", "stack", 1),
        ("cleanup", "sandbox", 1),
    ]
    assert_nothing_is_left(tmp_path)


def test_nothing_is_left_when_the_stack_never_gets_healthy(
    tmp_path: Path, backup_dir: Path
) -> None:
    drill_file = write_stack_drill(tmp_path, NEVER_HEALTHY, HTTP_CHECK, timeout=3)

    exit_code = run_cli(tmp_path, drill_file)

    assert exit_code == 1
    # Checket er ikke kørt: uden en stak er der ingen at spørge.
    assert stored_steps(tmp_path) == [
        ("fetch", "data", 1),
        ("check", "stack", 0),
        ("cleanup", "stack", 1),
        ("cleanup", "sandbox", 1),
    ]
    assert_nothing_is_left(tmp_path)


def test_ctrl_c_while_the_stack_starts_tears_everything_down(
    tmp_path: Path, backup_dir: Path
) -> None:
    drill_file = write_stack_drill(tmp_path, NEVER_HEALTHY, HTTP_CHECK, timeout=300)
    process = start_cli(tmp_path, drill_file)
    wait_for_container(process, "status=running")

    process.send_signal(signal.SIGINT)  # det samme signal, som Ctrl+C sender
    _, errors = process.communicate(timeout=120)

    assert process.returncode == 130
    assert "interrupted; everything the drill created has been removed" in errors
    assert "Traceback" not in errors
    assert not (tmp_path / "history.db").exists()
    assert_nothing_is_left(tmp_path)


# SIGTERM er det, `kill` og systemd sender. SIGHUP kommer, når terminalen eller
# ssh-forbindelsen bliver lukket.
@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGHUP], ids=["SIGTERM", "SIGHUP"])
def test_a_stop_signal_during_a_check_tears_everything_down(
    tmp_path: Path, backup_dir: Path, stop_signal: signal.Signals
) -> None:
    checks = """
[[checks]]
name = "a command that takes its time"
kind = "exec"
service = "web"
command = ["sleep", "300"]
timeout_seconds = 300
"""
    process = start_cli(tmp_path, write_stack_drill(tmp_path, WEB, checks))
    wait_for_container(process, "health=healthy")
    time.sleep(2)  # nu er `up --wait` færdig, og checket er i gang

    process.send_signal(stop_signal)
    _, errors = process.communicate(timeout=120)

    assert process.returncode == 130
    assert "interrupted; everything the drill created has been removed" in errors
    assert "Traceback" not in errors
    assert_nothing_is_left(tmp_path)


def test_files_written_as_root_are_removed_with_the_sandbox(
    tmp_path: Path, backup_dir: Path
) -> None:
    # Containeren kører som root og skriver i det gendannede data, som mange tjenester gør.
    # Stien "typo" findes ikke i sandkassen, så Docker opretter den, også som root.
    write_as_root = (
        "echo x > /www/made-by-root && mkdir -m 700 /www/locked && touch /www/locked/file"
        " && exec httpd -f -p 80 -h /www"
    )
    compose = f"""
services:
  web:
    image: busybox:1.37
    command: ["sh", "-c", "{write_as_root}"]
    volumes:
      - ${{RESTOREDRILL_SANDBOX}}/data:/www
      - ${{RESTOREDRILL_SANDBOX}}/typo:/typo
{HEALTHCHECK}
{CLOSED_NETWORK}
"""
    checks = """
[[checks]]
name = "the file was written by root"
kind = "exec"
service = "web"
command = ["stat", "-c", "%u", "/www/made-by-root"]
expect_stdout = "0"
"""

    exit_code = run_cli(tmp_path, write_stack_drill(tmp_path, compose, checks))

    assert exit_code == 0
    assert_nothing_is_left(tmp_path)


def test_an_image_built_for_the_drill_is_removed(tmp_path: Path, backup_dir: Path) -> None:
    (tmp_path / "Dockerfile").write_text('FROM busybox:1.37\nCMD ["sleep", "600"]\n')
    compose = f"""
services:
  web:
    build: .
{CLOSED_NETWORK}
"""
    checks = """
[[checks]]
name = "the built image runs"
kind = "exec"
service = "web"
command = ["echo", "hello"]
expect_stdout = "hello"
"""

    exit_code = run_cli(tmp_path, write_stack_drill(tmp_path, compose, checks))

    assert exit_code == 0
    assert_nothing_is_left(tmp_path)


def test_root_files_from_a_built_image_are_removed_before_the_image(
    tmp_path: Path, backup_dir: Path
) -> None:
    # Kun `build`, intet `image`: det byggede image er det eneste, `chown` kan køre i. Det må
    # derfor først slettes, når sandkassen er væk.
    (tmp_path / "Dockerfile").write_text('FROM busybox:1.37\nCMD ["sleep", "600"]\n')
    compose = f"""
services:
  web:
    build: .
    volumes:
      - ${{RESTOREDRILL_SANDBOX}}/data:/www
{CLOSED_NETWORK}
"""
    # Checket selv skriver som root: en låst mappe, som vi ikke kan slette uden Docker.
    checks = """
[[checks]]
name = "root writes a locked folder"
kind = "exec"
service = "web"
command = ["sh", "-c", "mkdir -m 700 /www/locked && touch /www/locked/x && stat -c %u /www/locked"]
expect_stdout = "0"
"""

    exit_code = run_cli(tmp_path, write_stack_drill(tmp_path, compose, checks))

    assert exit_code == 0
    assert stored_steps(tmp_path)[-3:] == [
        ("cleanup", "stack", 1),
        ("cleanup", "sandbox", 1),
        ("cleanup", "images", 1),
    ]
    assert_nothing_is_left(tmp_path)


def test_compose_file_that_publishes_a_port_is_refused_before_anything_starts(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    compose = WEB.replace("    volumes:\n", '    ports: ["8080:80"]\n    volumes:\n', 1)
    assert "ports" in compose

    exit_code = run_cli(tmp_path, write_stack_drill(tmp_path, compose, HTTP_CHECK))

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "publishes a port" in captured.err
    assert "Traceback" not in captured.err
    assert not (tmp_path / "history.db").exists()
    assert_nothing_is_left(tmp_path)


def test_compose_file_that_compose_cannot_read_gives_exit_2(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = write_stack_drill(tmp_path, "services: [this is not a compose file", HTTP_CHECK)

    exit_code = run_cli(tmp_path, drill_file)

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "compose.yml" in captured.err
    assert "Traceback" not in captured.err
    assert_nothing_is_left(tmp_path)
