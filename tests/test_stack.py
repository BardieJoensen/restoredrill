"""Tester sikkerhedsreglerne for Compose-filen og tjekket af Docker, uden at starte Docker.

Reglerne får det samme indhold, som `docker compose config --format json` giver.
At formen passer med den rigtige Docker, viser test_stack_integration.py.
"""

from pathlib import Path
from typing import Any

import pytest

from restoredrill import proc
from restoredrill.stack import StackError, check_engine, safety_problems

PROJECT = "restoredrill-abc123"


def safe_config(sandbox: Path) -> dict[str, Any]:
    """En stak, der overholder alle reglerne: lukket netværk og kun data fra sandkassen."""
    return {
        "name": PROJECT,
        "networks": {"default": {"name": f"{PROJECT}_default", "ipam": {}, "internal": True}},
        "services": {
            "web": {
                "image": "busybox:1.37",
                "networks": {"default": None},
                "volumes": [
                    {"type": "bind", "source": str(sandbox / "data"), "target": "/www", "bind": {}},
                    {"type": "volume", "source": "scratch", "target": "/scratch", "volume": {}},
                ],
            }
        },
        "volumes": {"scratch": {"name": f"{PROJECT}_scratch"}},
    }


def publish_port(config: dict[str, Any]) -> None:
    config["services"]["web"]["ports"] = [
        {"mode": "ingress", "target": 80, "published": "8080", "protocol": "tcp"}
    ]


def open_network(config: dict[str, Any]) -> None:
    del config["networks"]["default"]["internal"]


def external_network(config: dict[str, Any]) -> None:
    config["networks"]["default"] = {"name": "proxy", "external": True, "internal": True}


def named_network(config: dict[str, Any]) -> None:
    config["networks"]["default"]["name"] = "production_default"


def mount_host_folder(config: dict[str, Any]) -> None:
    config["services"]["web"]["volumes"].append(
        {"type": "bind", "source": "/srv/nextcloud/data", "target": "/data", "bind": {}}
    )


def host_networking(config: dict[str, Any]) -> None:
    config["services"]["web"]["network_mode"] = "host"


def privileged(config: dict[str, Any]) -> None:
    config["services"]["web"]["privileged"] = True


def external_volume(config: dict[str, Any]) -> None:
    config["volumes"]["scratch"] = {"name": "nextcloud_data", "external": True}


def named_volume(config: dict[str, Any]) -> None:
    config["volumes"]["scratch"]["name"] = "nextcloud_data"


def volume_with_driver_options(config: dict[str, Any]) -> None:
    config["volumes"]["scratch"]["driver_opts"] = {"type": "nfs", "device": ":/srv/data"}


# Hver ændring gør den sikre stak usikker på én måde, og teksten skal stå i afvisningen.
UNSAFE = {
    "published port": (publish_port, "publishes a port"),
    "network that is not internal": (open_network, "not internal"),
    "external network": (external_network, "not created for this drill"),
    "network with a fixed name": (named_network, "not created for this drill"),
    "host mount outside the sandbox": (mount_host_folder, "/srv/nextcloud/data"),
    "host networking": (host_networking, "network mode 'host'"),
    "privileged mode": (privileged, "privileged"),
    "external volume": (external_volume, "not created for this drill"),
    "volume with a fixed name": (named_volume, "not created for this drill"),
    "volume with driver options": (volume_with_driver_options, "driver"),
}


def test_a_safe_compose_file_has_no_problems(tmp_path: Path) -> None:
    assert safety_problems(safe_config(tmp_path), PROJECT, tmp_path) == []


@pytest.mark.parametrize("case", UNSAFE.keys())
def test_validator_refuses(tmp_path: Path, case: str) -> None:
    change, expected = UNSAFE[case]
    config = safe_config(tmp_path)
    change(config)

    problems = safety_problems(config, PROJECT, tmp_path)

    assert len(problems) == 1
    assert expected in problems[0]


def test_a_link_that_leads_a_mount_out_of_the_sandbox_is_refused(tmp_path: Path) -> None:
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    production = tmp_path / "production-data"
    production.mkdir()
    # Stien i Compose-filen ligger i sandkassen, men et link i backup'en fører den ud igen.
    (sandbox / "data").symlink_to(production)

    problems = safety_problems(safe_config(sandbox), PROJECT, sandbox)

    assert len(problems) == 1
    assert "outside the sandbox" in problems[0]


def fake_docker_info(
    monkeypatch: pytest.MonkeyPatch, exit_code: int, stdout: str, stderr: str = ""
) -> None:
    """Lad `docker info` svare det givne i stedet for at spørge den rigtige Docker."""

    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        assert command[:2] == ["docker", "info"]
        return proc.Finished(exit_code=exit_code, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(proc, "run", run)


def test_docker_engine_on_linux_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_docker_info(monkeypatch, 0, "Ubuntu 26.04.1 LTS\n")

    check_engine()  # rejser ikke noget


def test_docker_desktop_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_docker_info(monkeypatch, 0, "Docker Desktop\n")

    with pytest.raises(StackError) as error:
        check_engine()

    assert "Docker Desktop" in str(error.value)


def test_a_docker_that_does_not_answer_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_docker_info(monkeypatch, 1, "", "Cannot connect to the Docker daemon\n")

    with pytest.raises(StackError) as error:
        check_engine()

    assert "Cannot connect to the Docker daemon" in str(error.value)


def test_a_missing_docker_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        raise proc.ProcError("cannot run docker: No such file or directory")

    monkeypatch.setattr(proc, "run", run)

    with pytest.raises(StackError) as error:
        check_engine()

    assert "cannot run docker" in str(error.value)
