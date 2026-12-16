"""Tester sikkerhedsreglerne for Compose-filen og tjekket af Docker, uden at starte Docker.

Reglerne får det samme indhold, som `docker compose config --format json` giver.
At formen passer med den rigtige Docker, viser test_stack_integration.py.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from restoredrill import proc
from restoredrill.config import StackConfig
from restoredrill.stack import Stack, StackError, check_engine, safety_problems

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


def volumes_from_another_container(config: dict[str, Any]) -> None:
    config["services"]["web"]["volumes_from"] = ["container:production-db"]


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
    "volumes from a container outside the stack": (
        volumes_from_another_container,
        "container:production-db",
    ),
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


def test_volumes_from_a_service_in_the_same_stack_are_allowed(tmp_path: Path) -> None:
    config = safe_config(tmp_path)
    config["services"]["web"]["volumes_from"] = ["database:ro"]

    assert safety_problems(config, PROJECT, tmp_path) == []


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


def stack_after_teardown(
    monkeypatch: pytest.MonkeyPatch, folder: Path, containers: str, listing_exit: int = 0
) -> Stack:
    """En stak, hvor `down` lykkes, og Docker bagefter melder `containers` som tilbage."""

    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        if command[1] == "container":
            return proc.Finished(exit_code=listing_exit, stdout=containers, stderr="")
        return proc.Finished(exit_code=0, stdout="", stderr="")

    monkeypatch.setattr(proc, "run", run)
    return Stack(StackConfig(compose_file=folder / "compose.yml"), folder)


def test_teardown_passes_when_docker_has_nothing_left(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stack = stack_after_teardown(monkeypatch, tmp_path, containers="")

    assert "removed" in stack.down()


def test_teardown_fails_when_docker_still_has_a_container(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # `down` sagde exit-kode 0, men containeren findes stadig: så er der ikke ryddet op.
    stack = stack_after_teardown(monkeypatch, tmp_path, containers="4f2a9c\n")

    with pytest.raises(StackError) as error:
        stack.down()

    assert "container 4f2a9c" in str(error.value)


def test_teardown_fails_when_docker_cannot_say_what_is_left(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stack = stack_after_teardown(monkeypatch, tmp_path, containers="", listing_exit=1)

    with pytest.raises(StackError) as error:
        stack.down()

    assert "could not be listed" in str(error.value)


@pytest.mark.parametrize(
    ("sandbox_name", "project"),
    [
        ("restoredrill-ab12cd34", "restoredrill-ab12cd34"),
        ("restoredrill-pyeg8aa_", "restoredrill-pyeg8aa-"),  # fandt selvtesten
        ("restoredrill-_ab_12cd", "restoredrill--ab-12cd"),
    ],
)
def test_the_project_name_gives_valid_image_names(
    tmp_path: Path, sandbox_name: str, project: str
) -> None:
    # tempfile bruger a-z, 0-9 og "_" i navnet. Compose kalder et bygget image
    # <projekt>-<tjeneste>, og "restoredrill-pyeg8aa_-web" afviser Docker som navn.
    stack = Stack(StackConfig(compose_file=tmp_path / "compose.yml"), tmp_path / sandbox_name)

    assert stack.project == project
    image = f"{stack.project}-web"
    # Docker: små bogstaver og tal, adskilt af ".", "_", "__" eller en eller flere "-".
    assert re.fullmatch(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*", image), image


def validated_stack(monkeypatch: pytest.MonkeyPatch, folder: Path, worker: dict[str, Any]) -> Stack:
    """En stak efter validate(), hvor Compose-filen har `web` og en tjeneste `worker`."""
    sandbox = folder / PROJECT
    config = safe_config(sandbox)
    config["services"]["worker"] = worker

    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        return proc.Finished(exit_code=0, stdout=json.dumps(config), stderr="")

    monkeypatch.setattr(proc, "run", run)
    stack = Stack(StackConfig(compose_file=folder / "compose.yml"), sandbox)
    stack.validate()
    return stack


def test_a_service_that_is_only_built_gets_the_image_name_compose_gives_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # `docker compose config` viser intet image for en tjeneste med kun `build`, men Compose
    # kalder det byggede image <projekt>-<tjeneste>. Oprydningen skal kende navnet.
    stack = validated_stack(monkeypatch, tmp_path, {"build": {"context": str(tmp_path)}})

    assert stack.built_images == [f"{PROJECT}-worker"]
    assert stack.images == ["busybox:1.37", f"{PROJECT}-worker"]


def test_a_built_service_with_its_own_image_name_is_not_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Med `image:` ved siden af `build` har imaget et navn, brugeren har valgt. Det bliver.
    worker = {"build": {"context": str(tmp_path)}, "image": "my-worker:1"}
    stack = validated_stack(monkeypatch, tmp_path, worker)

    assert stack.built_images == []
    assert stack.images == ["busybox:1.37", "my-worker:1"]


def test_images_that_cannot_be_removed_fail_the_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        return proc.Finished(exit_code=1, stdout="", stderr="image is in use\n")

    monkeypatch.setattr(proc, "run", run)
    stack = Stack(StackConfig(compose_file=tmp_path / "compose.yml"), tmp_path / PROJECT)

    with pytest.raises(StackError) as error:
        stack.remove_images()

    assert "not removed: image is in use" in str(error.value)


def stack_after_up(monkeypatch: pytest.MonkeyPatch, folder: Path, listing: str) -> Stack:
    """En stak, hvor `up --wait` melder exit 0, og `ps` bagefter viser `listing`."""

    def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> proc.Finished:
        if "ps" in command:
            return proc.Finished(exit_code=0, stdout=listing, stderr="")
        return proc.Finished(exit_code=0, stdout="", stderr="")

    monkeypatch.setattr(proc, "run", run)
    return Stack(StackConfig(compose_file=folder / "compose.yml"), folder)


def container(service: str, state: str, health: str) -> str:
    """Én linje, som `docker compose ps --format json` skriver den (kun de felter, vi bruger)."""
    return json.dumps({"Service": service, "State": state, "Health": health})


@pytest.mark.parametrize(
    "listing",
    [
        container("web", "running", "healthy"),
        container("web", "running", ""),  # ingen healthcheck: kører er nok
        container("web", "running", "healthy") + "\n" + container("db", "running", ""),
        # Ældre Compose skriver én JSON-liste i stedet for én linje pr. container.
        "[" + container("web", "running", "healthy") + "]",
    ],
    ids=["healthy", "no healthcheck", "two services", "older compose"],
)
def test_up_passes_when_every_container_runs_and_is_healthy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, listing: str
) -> None:
    assert stack_after_up(monkeypatch, tmp_path, listing).up() == "all services are running"


@pytest.mark.parametrize(
    ("listing", "named"),
    [
        (container("web", "running", "starting"), "web (health: starting)"),
        (container("web", "running", "unhealthy"), "web (health: unhealthy)"),
        (container("web", "exited", ""), "web (exited)"),
        (container("web", "running", "healthy") + "\n" + container("db", "restarting", ""), "db"),
        ("", "no containers"),
    ],
    ids=["starting", "unhealthy", "exited", "one of two", "nothing"],
)
def test_up_fails_when_compose_says_ready_but_a_container_is_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, listing: str, named: str
) -> None:
    # Compose kan melde exit 0, når --wait-timeout løber ud (set i CI): tro ikke kun på den.
    with pytest.raises(StackError) as error:
        stack_after_up(monkeypatch, tmp_path, listing).up()

    assert "did not become ready" in str(error.value)
    assert named in str(error.value)
