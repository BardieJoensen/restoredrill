"""Tester rclone-kilden med et falsk rclone, så testen hverken kræver rclone eller netværk."""

import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError
from test_restic import almost_full_disk, no_program

from restoredrill import proc, sources
from restoredrill.config import RcloneSourceConfig, SourceConfig
from restoredrill.sources import RcloneSource, SourceError, SourceSetupError, rclone_folder

REMOTE = "nas:backups/nextcloud"


class FakeRclone:
    """Står i stedet for proc.run og svarer, som rclone gør. Husker hver kommando."""

    def __init__(self, size: str = '{"count": 2, "bytes": 1200, "sizeless": 0}') -> None:
        self.size = size
        self.commands: list[list[str]] = []
        self.copy_exit = 0
        self.copy_error = ""
        self.copy_files = True  # False: remoten er tom, og rclone kopierer ingenting

    def run(
        self, command: list[str], timeout: float, env: dict[str, str] | None = None
    ) -> proc.Finished:
        self.commands.append(command)
        if command[1] == "size":
            return proc.Finished(exit_code=0, stdout=self.size, stderr="")
        target = Path(command[-1])
        # Kun en kopi ind i sandkassen lægger filer: står argumenterne byttet om, er det sidste
        # remoten, og så skal testen fejle på kommandoen, ikke på den falske kopi.
        copies = command[1] == "copy" and self.copy_exit == 0 and self.copy_files
        if copies and target.parent.is_dir():
            target.mkdir()  # rclone laver selv målmappen
            (target / "a.txt").write_text("a")
            (target / "sub").mkdir()
            (target / "sub" / "b.txt").write_text("b")
        return proc.Finished(exit_code=self.copy_exit, stdout="", stderr=self.copy_error)


def rclone_installed(name: str) -> str:
    """Står i stedet for shutil.which: rclone er installeret."""
    return "/usr/bin/rclone"


def make_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeRclone) -> RcloneSource:
    monkeypatch.setattr(proc, "run", fake.run)
    monkeypatch.setattr(sources.shutil, "which", rclone_installed)
    (tmp_path / "sandbox").mkdir()
    return RcloneSource(RcloneSourceConfig(name="data", kind="rclone", remote=REMOTE))


def test_copies_the_remote_into_the_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRclone()
    target = tmp_path / "sandbox" / "data"

    message = make_source(tmp_path, monkeypatch, fake).fetch(target)

    assert (target / "sub" / "b.txt").read_text() == "b"
    assert message == f"copied 2 file(s) from {REMOTE}"


def test_every_command_is_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRclone()
    target = tmp_path / "sandbox" / "data"

    make_source(tmp_path, monkeypatch, fake).fetch(target)

    # size læser kun. copy læser fra remoten og skriver kun i sandkassen: remoten står først.
    assert [command[:2] for command in fake.commands] == [["rclone", "size"], ["rclone", "copy"]]
    assert fake.commands[0][-1] == REMOTE
    assert fake.commands[1][-2:] == [REMOTE, str(target)]


def test_a_remote_that_does_not_exist_fails_with_rclones_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRclone()
    fake.copy_exit = 3
    fake.copy_error = "ERROR : : error reading source root directory: directory not found\n"

    with pytest.raises(SourceError) as error:
        make_source(tmp_path, monkeypatch, fake).fetch(tmp_path / "sandbox" / "data")

    assert "directory not found" in str(error.value)
    assert REMOTE in str(error.value)


def test_too_little_disk_space_is_refused_before_copying(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRclone()
    source = make_source(tmp_path, monkeypatch, fake)
    monkeypatch.setattr(sources.shutil, "disk_usage", almost_full_disk)

    with pytest.raises(SourceSetupError) as error:
        source.fetch(tmp_path / "sandbox" / "data")

    assert "1,200 bytes" in str(error.value)
    assert [command[1] for command in fake.commands] == ["size"]


def test_an_unexpected_answer_from_rclone_size_fails_the_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRclone(size="Total objects: 2")

    with pytest.raises(SourceError) as error:
        make_source(tmp_path, monkeypatch, fake).fetch(tmp_path / "sandbox" / "data")

    assert "unexpected answer from rclone size" in str(error.value)


def test_check_ready_refuses_a_machine_without_rclone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources.shutil, "which", no_program)
    source = RcloneSource(RcloneSourceConfig(name="data", kind="rclone", remote=REMOTE))

    with pytest.raises(SourceSetupError) as error:
        source.check_ready()

    assert "rclone is not installed" in str(error.value)


@pytest.mark.parametrize(
    "remote",
    [
        "nas:backups/nextcloud",
        "nas:",  # hele remoten
        "my-nas.2:/srv/backup with spaces",
    ],
)
def test_a_remote_with_a_name_and_a_path_is_accepted(remote: str) -> None:
    config = TypeAdapter(SourceConfig).validate_python(
        {"name": "data", "kind": "rclone", "remote": remote}
    )

    assert isinstance(config, RcloneSourceConfig)


@pytest.mark.parametrize(
    "remote",
    [
        "/srv/backup",  # en mappe på maskinen er kind = "local"
        "--config=/etc/other.conf:x",  # ville blive læst som en indstilling til rclone
        "-v:x",
        "nas",  # intet kolon: rclone ville læse det som en lokal mappe
        "",
    ],
)
def test_a_remote_that_rclone_could_misread_is_refused(remote: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(SourceConfig).validate_python(
            {"name": "data", "kind": "rclone", "remote": remote}
        )


def test_the_size_answer_is_read_as_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRclone(size=json.dumps({"count": 1, "bytes": 5, "sizeless": 0}))

    make_source(tmp_path, monkeypatch, fake).fetch(tmp_path / "sandbox" / "data")

    assert fake.commands[0][2] == "--json"


def test_an_empty_remote_fails_the_fetch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRclone(size='{"count": 0, "bytes": 0, "sizeless": 0}')
    fake.copy_files = False

    with pytest.raises(SourceError) as error:
        make_source(tmp_path, monkeypatch, fake).fetch(tmp_path / "sandbox" / "data")

    assert f"no files at {REMOTE}" in str(error.value)


@pytest.mark.parametrize(
    ("exit_code", "stdout", "folder"),
    [
        (
            0,
            json.dumps({"Root": "/srv/backup", "String": "Local file system at /srv/backup"}),
            "/srv/backup",
        ),
        (0, json.dumps({"Root": "backups", "String": "sftp://nas:22/backups"}), None),
        (1, "", None),  # remoten svarer ikke: vi ved det ikke
        (0, "not json", None),
    ],
    ids=["local", "sftp", "error", "not json"],
)
def test_rclone_folder_is_the_local_folder_or_none(
    monkeypatch: pytest.MonkeyPatch, exit_code: int, stdout: str, folder: str | None
) -> None:
    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        assert command[1:3] == ["backend", "features"]
        return proc.Finished(exit_code=exit_code, stdout=stdout, stderr="")

    monkeypatch.setattr(proc, "run", run)

    assert rclone_folder(REMOTE) == (Path(folder) if folder is not None else None)


def test_rclone_folder_is_none_when_rclone_cannot_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        raise proc.ProcError("rclone did not finish within 60 s")

    monkeypatch.setattr(proc, "run", run)

    assert rclone_folder(REMOTE) is None
