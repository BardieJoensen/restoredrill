"""Tester hele vejen igennem: kommandolinje -> drill-fil -> kopi -> check -> historik."""

import sqlite3
import tomllib
from pathlib import Path

import httpx
import pytest
from conftest import BACKUP_FILES, write_drill, write_stack_drill
from test_restic import almost_full_disk, make_setup, no_program, restic_installed

from restoredrill import notify, proc, sources
from restoredrill.cli import main
from restoredrill.config import NotifyConfig
from restoredrill.results import RunResult
from restoredrill.sources import LocalSource


def run_cli(tmp_path: Path, drill_file: Path) -> int:
    """Kør `restoredrill run` med historik og sandkasse i testens egen mappe."""
    workdir = tmp_path / "work"
    workdir.mkdir(exist_ok=True)
    return main(
        ["run", str(drill_file), "--db", str(tmp_path / "history.db"), "--workdir", str(workdir)]
    )


def read_history(tmp_path: Path) -> tuple[list[tuple[str, int]], list[tuple[str, str, int, str]]]:
    """Læs historikken direkte med SQL, så testen ikke stoler på koden, den tester."""
    connection = sqlite3.connect(tmp_path / "history.db")
    runs = connection.execute("SELECT drill, passed FROM runs").fetchall()
    steps = connection.execute(
        "SELECT phase, name, passed, message FROM steps ORDER BY position"
    ).fetchall()
    connection.close()
    return runs, steps


def test_run_passes_and_is_stored(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run_cli(tmp_path, write_drill(tmp_path))

    assert exit_code == 0
    assert "PASS" in capsys.readouterr().out
    runs, steps = read_history(tmp_path)
    assert runs == [("demo", 1)]
    assert [(phase, name, passed) for phase, name, passed, _ in steps] == [
        ("fetch", "data", 1),
        ("check", "important files", 1),
        ("cleanup", "sandbox", 1),
    ]


def test_run_leaves_no_sandbox_and_does_not_touch_the_backup(
    tmp_path: Path, backup_dir: Path
) -> None:
    run_cli(tmp_path, write_drill(tmp_path))

    assert list((tmp_path / "work").iterdir()) == []
    for name in BACKUP_FILES:
        assert (backup_dir / name).read_text() == f"content of {name}\n"


def test_run_fails_when_a_required_file_is_missing(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = write_drill(tmp_path, paths=["notes.txt", "db/users.sqlite"])

    exit_code = run_cli(tmp_path, drill_file)

    assert exit_code == 1
    assert "FAIL" in capsys.readouterr().out
    runs, steps = read_history(tmp_path)
    assert runs == [("demo", 0)]
    phase, name, passed, message = steps[1]
    assert (phase, name, passed) == ("check", "important files", 0)
    assert "db/users.sqlite" in message
    assert "notes.txt" not in message
    assert list((tmp_path / "work").iterdir()) == []


def test_run_fails_when_the_backup_folder_is_gone(tmp_path: Path) -> None:
    exit_code = run_cli(tmp_path, write_drill(tmp_path, source_path="no-such-backup"))

    assert exit_code == 1
    runs, steps = read_history(tmp_path)
    assert runs == [("demo", 0)]
    # Checket er ikke kørt, og et check, der ikke er kørt, må ikke tælle som bestået.
    assert [(phase, passed) for phase, _, passed, _ in steps] == [("fetch", 0), ("cleanup", 1)]


BAD_DRILL_FILES = {
    "not toml": 'name = "demo"\n[[sources',
    # Ellers en gyldig fil: kun den ukendte nøgle må være grunden til, at den bliver afvist.
    "unknown key": (
        'name = "demo"\ncolour = "red"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a.txt"]\n'
    ),
    "notify address with a bad port": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a.txt"]\n'
        '[notify]\nurl = "http://ntfy.example:abc/drills"\n'
    ),
    "no sources": 'name = "demo"\nsources = []\nchecks = []\n',
    "unknown source kind": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "ftp"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a"]\n'
    ),
    "check points at unknown source": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "other"\npaths = ["a"]\n'
    ),
    "path leaves the sandbox": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["../../etc/passwd"]\n'
    ),
    "absolute check path": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["/etc/passwd"]\n'
    ),
    "two sources with the same name": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a"]\n'
    ),
    "unknown check kind": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "ping"\nsource = "data"\n'
    ),
    "stack check without a stack": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "http"\nservice = "web"\n'
    ),
    "compose file that does not exist": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[stack]\ncompose_file = "no-such-compose.yml"\n'
        '[[checks]]\nname = "c"\nkind = "http"\nservice = "web"\n'
    ),
    "http path without a leading slash": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[stack]\ncompose_file = "drill.toml"\n'
        '[[checks]]\nname = "c"\nkind = "http"\nservice = "web"\npath = "status"\n'
    ),
    "restic password variable with a bad name": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "restic"\nrepository = "/r"\npassword_env = "A-B"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a"]\n'
    ),
    "restic folder that is not absolute": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "restic"\nrepository = "/r"\npassword_env = "P"\n'
        'path = "srv"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a"]\n'
    ),
    "restic snapshot that is not an id": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "restic"\nrepository = "/r"\npassword_env = "P"\n'
        'snapshot = "--no-lock=false"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a"]\n'
    ),
    "password in the restic repository address": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "restic"\npassword_env = "P"\n'
        'repository = "rest:https://drill:secret@backup.example/"\n'
        '[[checks]]\nname = "c"\nkind = "files"\nsource = "data"\npaths = ["a"]\n'
    ),
    "hash that is not a SHA-256": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "hash"\nsource = "data"\nfiles = { "a" = "abc" }\n'
    ),
    "sqlite database outside the source": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "sqlite"\nsource = "data"\npath = "../x.db"\n'
    ),
    "nul character in a check path": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "sqlite"\nsource = "data"\npath = "a\\u0000b.db"\n'
    ),
    "negative row minimum": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[[checks]]\nname = "c"\nkind = "sqlite"\nsource = "data"\npath = "x.db"\n'
        "min_rows = { notes = -1 }\n"
    ),
    "exec check without a command": (
        'name = "demo"\n'
        '[[sources]]\nname = "data"\nkind = "local"\npath = "backup"\n'
        '[stack]\ncompose_file = "drill.toml"\n'
        '[[checks]]\nname = "c"\nkind = "exec"\nservice = "web"\ncommand = []\n'
    ),
}


@pytest.mark.parametrize("text", BAD_DRILL_FILES.values(), ids=BAD_DRILL_FILES.keys())
def test_bad_drill_file_gives_exit_2_and_a_message(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    drill_file = tmp_path / "drill.toml"
    drill_file.write_text(text)

    exit_code = run_cli(tmp_path, drill_file)

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "error" in captured.err
    assert "Traceback" not in captured.err
    # En ugyldig drill-fil er ikke en øvelse, så der må ikke stå noget i historikken.
    assert not (tmp_path / "history.db").exists()


def test_missing_drill_file_gives_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run_cli(tmp_path, tmp_path / "does-not-exist.toml")

    assert exit_code == 2
    assert "does-not-exist.toml" in capsys.readouterr().err


def test_drill_file_that_is_not_text_gives_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = tmp_path / "drill.toml"
    drill_file.write_bytes(b'name = "\xff\xfe"\n')  # ikke gyldig UTF-8

    assert run_cli(tmp_path, drill_file) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_missing_workdir_gives_exit_2(tmp_path: Path, backup_dir: Path) -> None:
    drill_file = write_drill(tmp_path)

    exit_code = main(["run", str(drill_file), "--workdir", str(tmp_path / "nowhere")])

    assert exit_code == 2


def test_workdir_inside_the_backup_is_refused_before_anything_is_created(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = write_drill(tmp_path)
    before = sorted(backup_dir.rglob("*"))

    exit_code = main(
        ["run", str(drill_file), "--db", str(tmp_path / "history.db"), "--workdir", str(backup_dir)]
    )

    assert exit_code == 2
    assert "inside the backup" in capsys.readouterr().err
    assert sorted(backup_dir.rglob("*")) == before
    assert not (tmp_path / "history.db").exists()


def test_workdir_that_cannot_be_written_gives_exit_3(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = write_drill(tmp_path)
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)  # kan læses, men der kan ikke oprettes noget i den

    exit_code = main(["run", str(drill_file), "--workdir", str(locked)])

    assert exit_code == 3
    assert "cannot create a sandbox" in capsys.readouterr().err


def test_history_file_that_is_not_a_database_gives_exit_3(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "history.db").write_text("this is not a database, but it is long enough to be read")

    exit_code = run_cli(tmp_path, write_drill(tmp_path))

    captured = capsys.readouterr()
    assert exit_code == 3
    assert "could not store the run" in captured.err
    assert "Traceback" not in captured.err
    assert "PASS" in captured.out  # resultatet vises, selv om det ikke kunne gemmes


def test_docker_desktop_gives_exit_3_and_fetches_nothing(
    tmp_path: Path,
    backup_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        commands.append(command)
        return proc.Finished(exit_code=0, stdout="Docker Desktop\n", stderr="")

    def fetch(self: LocalSource, target: Path) -> str:
        raise AssertionError("nothing may be fetched when the stack cannot run on this machine")

    monkeypatch.setattr(proc, "run", run)
    monkeypatch.setattr(LocalSource, "fetch", fetch)
    checks = '[[checks]]\nname = "c"\nkind = "http"\nservice = "web"\n'

    exit_code = run_cli(tmp_path, write_stack_drill(tmp_path, "services: {}\n", checks))

    captured = capsys.readouterr()
    assert exit_code == 3
    assert "Docker Desktop" in captured.err
    assert "Traceback" not in captured.err
    assert [command[:2] for command in commands] == [["docker", "info"]]
    assert list((tmp_path / "work").iterdir()) == []
    assert not (tmp_path / "history.db").exists()


RESTIC_DRILL = """
name = "demo"

[[sources]]
name = "data"
kind = "restic"
repository = "/backups/app"
password_env = "DRILL_TEST_PASSWORD"

[[checks]]
name = "c"
kind = "files"
source = "data"
paths = ["a"]
"""


@pytest.mark.parametrize("problem", ["restic missing", "password not set"])
def test_a_machine_that_cannot_run_restic_gives_exit_3_and_runs_nothing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        raise AssertionError(f"nothing may run when restic cannot: {command}")

    monkeypatch.setattr(proc, "run", run)
    if problem == "restic missing":
        monkeypatch.setenv("DRILL_TEST_PASSWORD", "secret")
        monkeypatch.setattr(sources.shutil, "which", no_program)
        expected = "restic is not installed"
    else:
        monkeypatch.delenv("DRILL_TEST_PASSWORD", raising=False)
        monkeypatch.setattr(sources.shutil, "which", restic_installed)
        expected = "DRILL_TEST_PASSWORD is not set"
    drill_file = tmp_path / "drill.toml"
    drill_file.write_text(RESTIC_DRILL)

    exit_code = run_cli(tmp_path, drill_file)

    captured = capsys.readouterr()
    assert exit_code == 3
    assert expected in captured.err
    assert "Traceback" not in captured.err
    assert list((tmp_path / "work").iterdir()) == []
    assert not (tmp_path / "history.db").exists()


def test_interrupt_gives_exit_130_after_cleanup(
    tmp_path: Path,
    backup_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fetch(self: LocalSource, target: Path) -> str:
        target.mkdir()
        (target / "half-restored.txt").write_text("the copy was under way")
        raise KeyboardInterrupt  # det, Python rejser, når brugeren trykker Ctrl+C

    monkeypatch.setattr(LocalSource, "fetch", fetch)

    exit_code = run_cli(tmp_path, write_drill(tmp_path))

    captured = capsys.readouterr()
    assert exit_code == 130
    assert "interrupted; everything the drill created has been removed" in captured.err
    assert "Traceback" not in captured.err
    assert list((tmp_path / "work").iterdir()) == []
    # En afbrudt øvelse har hverken bestået eller fejlet, så den står ikke i historikken.
    assert not (tmp_path / "history.db").exists()


def test_version_flag_prints_the_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    # Versionen står ét sted, i pyproject.toml, og --version skal vise netop den.
    pyproject = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
    assert f"restoredrill {pyproject['project']['version']}" in capsys.readouterr().out


def test_the_shipped_example_passes(tmp_path: Path) -> None:
    # README'en beder brugeren køre dette eksempel, så det skal blive ved med at virke.
    example = Path(__file__).parent.parent / "examples" / "minimal" / "drill.toml"

    assert run_cli(tmp_path, example) == 0


def test_too_little_disk_space_gives_exit_3_and_stores_nothing(
    tmp_path: Path,
    backup_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, restic = make_setup(monkeypatch)  # en falsk restic og adgangskoden i miljøet
    monkeypatch.setattr(sources.shutil, "which", restic_installed)
    monkeypatch.setattr(sources.shutil, "disk_usage", almost_full_disk)
    drill_file = tmp_path / "drill.toml"
    drill_file.write_text(RESTIC_DRILL.replace("DRILL_TEST_PASSWORD", "TEST_RESTIC_PASSWORD"))

    exit_code = run_cli(tmp_path, drill_file)

    captured = capsys.readouterr()
    assert exit_code == 3
    assert "not enough free disk space" in captured.err
    assert "restore" not in restic.subcommands()
    assert list((tmp_path / "work").iterdir()) == []
    assert not (tmp_path / "history.db").exists()


@pytest.mark.parametrize("prefix", ["", "local:"])
def test_workdir_inside_a_restic_repository_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], prefix: str
) -> None:
    repository = tmp_path / "repository"
    (repository / "data").mkdir(parents=True)
    drill_file = tmp_path / "drill.toml"
    drill_file.write_text(RESTIC_DRILL.replace("/backups/app", f"{prefix}{repository}"))

    exit_code = main(["run", str(drill_file), "--workdir", str(repository / "data")])

    assert exit_code == 2
    assert "inside the backup of source 'data'" in capsys.readouterr().err
    assert list((repository / "data").iterdir()) == []


def test_an_alert_that_cannot_be_sent_changes_nothing_but_a_warning(
    tmp_path: Path,
    backup_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    def send_to_a_dead_server(
        config: NotifyConfig, result: RunResult, transport: httpx.BaseTransport | None = None
    ) -> str | None:
        return original(config, result, httpx.MockTransport(refuse))

    original = notify.send_alert
    monkeypatch.setattr(notify, "send_alert", send_to_a_dead_server)
    drill_file = write_drill(tmp_path, paths=["no-such-file.txt"])
    drill_file.write_text(drill_file.read_text() + '\n[notify]\nurl = "https://ntfy.example/x"\n')

    exit_code = run_cli(tmp_path, drill_file)

    captured = capsys.readouterr()
    assert exit_code == 1  # den fejlede øvelse, ikke den fejlede alarm
    assert "could not send the alert" in captured.err
    runs, _ = read_history(tmp_path)
    assert runs == [("demo", 0)]


def test_validate_accepts_a_good_drill_file_and_runs_nothing(
    tmp_path: Path, backup_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["validate", str(write_drill(tmp_path))])

    assert exit_code == 0
    assert "is valid: 1 source(s), 1 check(s)" in capsys.readouterr().out


def test_validate_refuses_a_bad_drill_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    drill_file = tmp_path / "drill.toml"
    drill_file.write_text('name = "demo"\n')

    exit_code = main(["validate", str(drill_file)])

    assert exit_code == 2
    assert "sources" in capsys.readouterr().err
