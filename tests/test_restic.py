"""Tester restic-kilden uden et rigtigt restic: proc.run er byttet ud med en falsk udgave.

Den falske restic svarer, som den rigtige gør (se test_restic_integration.py for den rigtige),
og husker hver kommando, så testene kan se, hvad kilden bad restic om.
"""

import json
import shutil
from pathlib import Path
from typing import NamedTuple

import pytest

from restoredrill import proc, sources
from restoredrill.config import ResticSourceConfig
from restoredrill.sources import ResticSource, SourceError, SourceSetupError

PASSWORD = "hunter2-very-secret"
SNAPSHOT = {"id": "37129a4b" + "0" * 56, "short_id": "37129a4b", "time": "2026-12-14T03:00:00Z"}


class FakeRestic:
    """En falsk restic: svarer ud fra underkommandoen og husker alle kald."""

    def __init__(self, snapshots: list[dict[str, str]] | None = None) -> None:
        self.snapshots = [SNAPSHOT] if snapshots is None else snapshots
        self.commands: list[list[str]] = []
        self.envs: list[dict[str, str]] = []
        self.restore_answer = proc.Finished(exit_code=0, stdout="", stderr="")
        self.first_answer: proc.Finished | None = None  # erstatter svaret på det første kald

    def run(
        self, command: list[str], timeout: float, env: dict[str, str] | None = None
    ) -> proc.Finished:
        self.commands.append(command)
        self.envs.append(env or {})
        if self.first_answer is not None and len(self.commands) == 1:
            return self.first_answer
        if "snapshots" in command:
            return proc.Finished(exit_code=0, stdout=json.dumps(self.snapshots), stderr="")
        if "stats" in command:
            return proc.Finished(exit_code=0, stdout='{"total_size": 1000}', stderr="")
        if "restore" in command:
            target = Path(command[command.index("--target") + 1])
            target.mkdir(parents=True)
            (target / "restored.txt").write_text("from the snapshot\n")
            return self.restore_answer
        raise AssertionError(f"unexpected restic command: {command}")

    def subcommands(self) -> list[str]:
        """Navnet på restic-underkommandoen i hvert kald, fx ["snapshots", "stats", "restore"]."""
        return [next(part for part in command if part in KNOWN) for command in self.commands]


KNOWN = ("snapshots", "stats", "restore", "init", "backup", "forget", "prune", "unlock")


class DiskUsage(NamedTuple):
    """Samme felter som det, shutil.disk_usage() returnerer."""

    total: int
    used: int
    free: int


def almost_full_disk(path: object) -> DiskUsage:
    """Står i stedet for shutil.disk_usage: kun 999 bytes fri."""
    return DiskUsage(total=10**6, used=0, free=999)


def no_program(name: str) -> None:
    """Står i stedet for shutil.which: intet program er installeret."""
    return None


def restic_installed(name: str) -> str:
    """Står i stedet for shutil.which: restic er installeret."""
    return "/usr/bin/restic"


class Setup(NamedTuple):
    source: ResticSource
    restic: FakeRestic


def make_setup(
    monkeypatch: pytest.MonkeyPatch, restic: FakeRestic | None = None, path: str = "/srv/app"
) -> Setup:
    """Byg en restic-kilde med en falsk restic og adgangskoden sat i miljøet."""
    fake = restic or FakeRestic()
    monkeypatch.setattr(proc, "run", fake.run)
    monkeypatch.setenv("TEST_RESTIC_PASSWORD", PASSWORD)
    config = ResticSourceConfig(
        name="data",
        kind="restic",
        repository="/backups/app",
        password_env="TEST_RESTIC_PASSWORD",
        path=path,
    )
    return Setup(ResticSource(config), fake)


def test_restores_the_snapshot_it_looked_up_into_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, restic = make_setup(monkeypatch)

    message = source.fetch(tmp_path / "data")

    assert (tmp_path / "data" / "restored.txt").is_file()
    assert restic.subcommands() == ["snapshots", "stats", "restore"]
    # Det fulde id og ikke "latest": kommer der en ny snapshot midt i øvelsen, er det stadig
    # den samme, der bliver målt og gendannet.
    assert f"{SNAPSHOT['id']}:/srv/app" in restic.commands[2]
    assert "37129a4b" in message
    assert "2026-12-14" in message


def test_every_command_is_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, restic = make_setup(monkeypatch)

    source.fetch(tmp_path / "data")

    for command in restic.commands:
        assert command[0] == "restic"
        assert "--no-lock" in command  # ingen låsefil i backup'en
        assert "--no-cache" in command  # alt læses fra backup'en, som på en ny maskine


def test_the_password_goes_through_the_environment_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, restic = make_setup(monkeypatch)

    source.fetch(tmp_path / "data")

    for command, env in zip(restic.commands, restic.envs, strict=True):
        assert PASSWORD not in " ".join(command)  # kommandolinjen kan ses af alle med `ps`
        assert env["RESTIC_PASSWORD"] == PASSWORD


def test_a_wrong_password_fails_with_a_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    restic = FakeRestic()
    restic.first_answer = proc.Finished(12, "", "Fatal: wrong password or no key found\n")
    source, _ = make_setup(monkeypatch, restic)

    with pytest.raises(SourceError, match="wrong password") as error:
        source.fetch(tmp_path / "data")

    assert "TEST_RESTIC_PASSWORD" in str(error.value)
    assert PASSWORD not in str(error.value)


def test_a_password_in_restics_output_is_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    restic = FakeRestic()
    restic.restore_answer = proc.Finished(1, "", f"Fatal: cannot open key {PASSWORD}\n")
    source, _ = make_setup(monkeypatch, restic)

    with pytest.raises(SourceError) as error:
        source.fetch(tmp_path / "data")

    assert PASSWORD not in str(error.value)
    assert "***" in str(error.value)


def test_a_missing_repository_fails_with_a_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    restic = FakeRestic()
    restic.first_answer = proc.Finished(10, "", "Fatal: repository does not exist\n")
    source, _ = make_setup(monkeypatch, restic)

    with pytest.raises(SourceError, match="no restic repository at /backups/app"):
        source.fetch(tmp_path / "data")


def test_a_repository_without_the_snapshot_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, restic = make_setup(monkeypatch, FakeRestic(snapshots=[]))

    with pytest.raises(SourceError, match="no snapshot 'latest'"):
        source.fetch(tmp_path / "data")

    assert restic.subcommands() == ["snapshots"]


def test_a_folder_missing_from_the_snapshot_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    restic = FakeRestic()
    restic.restore_answer = proc.Finished(1, "", "path srv: not found\n")
    source, _ = make_setup(monkeypatch, restic, path="/srv/gone")

    with pytest.raises(SourceError, match="path srv: not found"):
        source.fetch(tmp_path / "data")


def test_too_little_disk_space_is_refused_before_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, restic = make_setup(monkeypatch)
    # Snapshotten fylder 1000 bytes (se FakeRestic), og der er kun 999 fri.
    monkeypatch.setattr(shutil, "disk_usage", almost_full_disk)

    with pytest.raises(SourceSetupError, match="not enough free disk space"):
        source.fetch(tmp_path / "data")

    assert "restore" not in restic.subcommands()


def test_check_ready_refuses_a_machine_without_restic(monkeypatch: pytest.MonkeyPatch) -> None:
    source, _ = make_setup(monkeypatch)
    monkeypatch.setattr(sources.shutil, "which", no_program)

    with pytest.raises(SourceSetupError, match="restic is not installed"):
        source.check_ready()


@pytest.mark.parametrize("value", [None, ""], ids=["not set", "empty"])
def test_check_ready_refuses_a_missing_password(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    source, _ = make_setup(monkeypatch)
    monkeypatch.setattr(sources.shutil, "which", restic_installed)
    if value is None:
        monkeypatch.delenv("TEST_RESTIC_PASSWORD")
    else:
        monkeypatch.setenv("TEST_RESTIC_PASSWORD", value)

    with pytest.raises(SourceSetupError, match="TEST_RESTIC_PASSWORD"):
        source.check_ready()
