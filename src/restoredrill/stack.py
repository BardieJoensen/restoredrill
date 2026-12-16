"""Starter tjenesten i en isoleret Docker-stak oven på det gendannede data, og river den ned igen.

Stakken er brugerens egen Compose-fil. Den må ikke kunne røre noget uden for øvelsen:
ingen åbne porte, intet netværk med vej ud, og ingen mapper eller volumes ud over sandkassen
og det, øvelsen selv opretter. Derfor bliver filen tjekket, før noget startes. Reglerne fanger
det, en Compose-fil kopieret fra driften typisk indeholder. De er ikke et værn mod en fil,
der er skrevet for at bryde ud (fx med `devices` eller `pid: host`). Filer fra `configs` og
`secrets` er tilladt: de er indstillinger, og Compose giver dem kun til læsning.

Compose-filen finder det gendannede data gennem miljøvariablen RESTOREDRILL_SANDBOX.
"""

import json
import os
from pathlib import Path
from typing import Any

from restoredrill import proc
from restoredrill.config import ConfigError, StackConfig

SANDBOX_VARIABLE = "RESTOREDRILL_SANDBOX"

# Tidsgrænser i sekunder.
QUICK = 30  # kommandoer, der kun spørger Docker om noget
SLACK = 30  # det, `up` får oven i stakkens egen grænse, så Compose selv når at melde fejlen
TEARDOWN = 120  # at fjerne stakken igen, og at tage sandkassens filer tilbage


class StackError(Exception):
    """Docker eller stakken gjorde ikke det, den skulle. Beskeden siger hvad.

    Under et trin (start, check, nedrivning) bliver fejlen til et fejlet trin. Før øvelsen
    er begyndt, betyder den, at maskinen ikke kan køre stakken, og programmet slutter med 3.
    """


def check_engine() -> None:
    """Rejs StackError, hvis Docker mangler, ikke svarer eller er Docker Desktop.

    Checks spørger containeren direkte på dens egen adresse. Det kan kun lade sig gøre på
    Linux med Docker Engine. Docker Desktop kører containerne i en virtuel maskine, som
    værten ikke kan nå ind i, så der ville alle http-checks fejle uden at sige hvorfor.
    """
    finished = _docker(["info", "--format", "{{.OperatingSystem}}"], QUICK)
    if finished.exit_code != 0:
        raise StackError(
            f"Docker does not answer: {proc.last_line(finished.stderr) or 'no output'}"
        )
    if "Docker Desktop" in finished.stdout:
        raise StackError(
            "a [stack] needs Docker Engine on Linux; "
            "with Docker Desktop the host cannot reach a container's address"
        )


def safety_problems(resolved: dict[str, Any], project: str, sandbox: Path) -> list[str]:
    """Find alt i Compose-filen, der bryder isolationen. En tom liste betyder, at den er i orden.

    `resolved` er det, `docker compose config --format json` skriver: filen, efter at Compose
    har sat variabler ind og skrevet korte former ud, så vi kun skal kende én form.
    """
    problems: list[str] = []
    for key, network in resolved.get("networks", {}).items():
        if _is_foreign(network, project):
            problems.append(f"network '{key}' is not created for this drill")
        elif not network.get("internal", False):
            problems.append(f"network '{key}' is not internal, so the service could call out")
    for key, volume in resolved.get("volumes", {}).items():
        if _is_foreign(volume, project):
            problems.append(f"volume '{key}' is not created for this drill")
        elif "driver" in volume or "driver_opts" in volume:
            # Fx et NFS-volume: det ville pege på de rigtige data og ikke på sandkassen.
            problems.append(f"volume '{key}' sets a driver or driver options")
    for key, service in resolved.get("services", {}).items():
        problems += _service_problems(key, service, sandbox)
    return problems


def _is_foreign(item: dict[str, Any], project: str) -> bool:
    """Sandt for et netværk eller volume, der findes i forvejen eller har fået et fast navn.

    Compose kalder det, den selv opretter, <projekt>_<nøgle>, og projektnavnet er nyt for hver
    øvelse. Alt andet kan være driftens eget, og `down --volumes` ville slette det bagefter.
    """
    return item.get("external", False) or not str(item.get("name")).startswith(f"{project}_")


def _service_problems(name: str, service: dict[str, Any], sandbox: Path) -> list[str]:
    """Reglerne for én tjeneste i Compose-filen."""
    problems: list[str] = []
    if service.get("ports"):
        problems.append(f"service '{name}' publishes a port on the host")
    if service.get("privileged", False):
        problems.append(f"service '{name}' runs privileged")
    network_mode = service.get("network_mode", "none")
    if network_mode != "none":
        problems.append(f"service '{name}' uses network mode '{network_mode}'")
    for origin in service.get("volumes_from", []):
        # "container:<navn>" er en container uden for stakken, og dens volumes er dens rigtige data.
        if origin.startswith("container:"):
            problems.append(f"service '{name}' takes volumes from '{origin}', outside the stack")
    for mount in service.get("volumes", []):
        if mount["type"] == "bind" and not _is_inside(Path(mount["source"]), sandbox):
            problems.append(f"service '{name}' mounts {mount['source']}, outside the sandbox")
    return problems


def _is_inside(path: Path, sandbox: Path) -> bool:
    """Sandt, hvis stien ligger i sandkassen, også efter at links er fulgt.

    resolve() følger links, så et link i backup'en ikke kan føre et mount ud af sandkassen.
    """
    return path.resolve().is_relative_to(sandbox.resolve())


class Stack:
    """Tjenestens Compose-stak under én øvelse: tjek, start, spørg og riv ned."""

    def __init__(self, config: StackConfig, sandbox: Path) -> None:
        """Husk Compose-filen, tidsgrænsen og sandkassen. Der startes ikke noget her."""
        self.compose_file = config.compose_file
        self.timeout = config.timeout_seconds
        self.sandbox = sandbox
        # Sandkassens navn er tilfældigt og nyt for hver øvelse (restoredrill-xxxxxxxx). Som
        # projektnavn giver det containere, netværk og volumes navne, som intet andet på
        # maskinen har, så oprydningen kun kan ramme det, øvelsen selv har lavet.
        # tempfile kan sætte "_" i navnet, og Compose kalder et bygget image <projekt>-<tjeneste>:
        # "..._-web" er ikke et gyldigt image-navn. "_" bliver derfor til "-". Den tilfældige
        # del indeholder aldrig "-", så to sandkasser kan stadig ikke få samme projektnavn.
        self.project = sandbox.name.replace("_", "-")
        self.started = False  # sættes af up(): først derfra er der noget at rive ned
        self.images: list[str] = []  # stakkens images, fundet af validate()
        self.built_images: list[str] = []  # dem af dem, Compose selv bygger til øvelsen

    def _compose(self, arguments: list[str], timeout: float) -> proc.Finished:
        """Kør `docker compose` for denne øvelses projekt og Compose-fil."""
        base = ["compose", "--project-name", self.project, "--file", str(self.compose_file)]
        return _docker(base + arguments, timeout, {SANDBOX_VARIABLE: str(self.sandbox)})

    def validate(self) -> None:
        """Rejs ConfigError, hvis Compose ikke kan læse filen, eller den bryder isolationen."""
        finished = self._compose(["config", "--format", "json"], QUICK)
        if finished.exit_code != 0:
            reason = finished.stderr.strip()
            raise ConfigError(f"compose file {self.compose_file} is not valid: {reason}")
        resolved = json.loads(finished.stdout)
        problems = safety_problems(resolved, self.project, self.sandbox)
        if problems:
            lines = "\n".join(f"  {problem}" for problem in problems)
            raise ConfigError(f"compose file {self.compose_file} is refused:\n{lines}")
        services = resolved["services"]
        # En tjeneste med kun `build` har intet image i Compose-filen. Compose kalder det
        # image, den bygger, <projekt>-<tjeneste>.
        self.built_images = [
            f"{self.project}-{name}" for name, service in services.items() if "image" not in service
        ]
        named = [service["image"] for service in services.values() if "image" in service]
        self.images = named + self.built_images

    def up(self) -> str:
        """Start stakken, og vent, til alle tjenester er klar. Rejser StackError ellers.

        `--wait` venter på hver tjenestes healthcheck. En tjeneste uden healthcheck tæller som
        klar, så snart dens proces kører.
        """
        self.started = True
        arguments = ["up", "--wait", "--wait-timeout", str(self.timeout)]
        finished = self._compose(arguments, self.timeout + SLACK)
        if finished.exit_code != 0:
            raise StackError(
                f"the stack did not become ready: {proc.last_line(finished.stderr) or 'no output'}"
            )
        # Compose kan melde exit 0, når --wait-timeout løber ud (set i CI). Derfor spørger vi
        # bagefter selv, om hver container kører og, hvis den har et healthcheck, er sund.
        not_ready = self._not_ready()
        if not_ready:
            raise StackError(f"the stack did not become ready: {', '.join(not_ready)}")
        return "all services are running"

    def _not_ready(self) -> list[str]:
        """Tjenesterne, hvis container ikke kører eller ikke er sund endnu, med deres tilstand."""
        listed = self._compose(["ps", "--all", "--format", "json"], QUICK)
        if listed.exit_code != 0:
            return [f"docker compose ps failed: {proc.last_line(listed.stderr) or 'no output'}"]
        text = listed.stdout.strip()
        # Nyere Compose skriver én JSON-linje pr. container, ældre én JSON-liste.
        if text.startswith("["):
            containers = json.loads(text)
        else:
            containers = [json.loads(line) for line in text.splitlines() if line.strip()]
        if not containers:
            return ["no containers"]
        problems: list[str] = []
        for container in containers:
            if container["State"] != "running":
                problems.append(f"{container['Service']} ({container['State']})")
            elif container["Health"] not in ("", "healthy"):  # "" betyder: intet healthcheck
                problems.append(f"{container['Service']} (health: {container['Health']})")
        return problems

    def address(self, service: str) -> str:
        """Find IP-adressen på tjenestens container på stakkens interne netværk."""
        listed = self._compose(["ps", "--quiet", service], QUICK)
        containers = listed.stdout.split()
        if listed.exit_code != 0 or not containers:
            raise StackError(f"service '{service}' has no running container")
        # Skabelonen skriver containerens adresse på hvert af dens netværk. Vi bruger den første.
        template = "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}"
        inspected = _docker(["inspect", "--format", template, containers[0]], QUICK)
        addresses = inspected.stdout.split()
        if inspected.exit_code != 0 or not addresses:
            raise StackError(f"service '{service}' has no address on the stack's network")
        return addresses[0]

    def exec(self, service: str, command: list[str], timeout: float) -> proc.Finished:
        """Kør en kommando inde i tjenestens container, og returnér exit-kode og output."""
        # -T: uden terminal, så outputtet kommer rent tilbage og kan sammenlignes.
        return self._compose(["exec", "-T", service, *command], timeout)

    def down(self) -> str:
        """Fjern stakkens containere, netværk og volumes, og spørg Docker, om de er væk.

        Rejser StackError, hvis noget er tilbage. --volumes: også dens volumes.
        --timeout 0: containerne stoppes straks, for deres data skal alligevel smides væk.
        De images, Compose har bygget, bliver liggende til remove_images().
        """
        arguments = ["down", "--volumes", "--remove-orphans", "--timeout", "0"]
        finished = self._compose(arguments, TEARDOWN)
        if finished.exit_code != 0:
            raise StackError(
                f"docker compose down failed: {proc.last_line(finished.stderr) or 'no output'}"
            )
        remaining = self._remaining()
        if remaining:
            raise StackError(f"left in Docker after teardown: {', '.join(remaining)}")
        return "containers, networks and volumes removed"

    def _remaining(self) -> list[str]:
        """Det i Docker, der stadig bærer projektets mærkat. Compose mærker alt, den opretter."""
        found: list[str] = []
        label = f"label=com.docker.compose.project={self.project}"
        for kind in (["container", "ls", "--all"], ["network", "ls"], ["volume", "ls"]):
            listed = _docker([*kind, "--quiet", "--filter", label], QUICK)
            if listed.exit_code != 0:
                # Kan vi ikke få svar, ved vi ikke, om det er væk, og det er ikke det samme som væk.
                found.append(f"{kind[0]}s could not be listed")
            found += [f"{kind[0]} {item}" for item in listed.stdout.split()]
        return found

    def remove_images(self) -> str:
        """Slet de images, Compose har bygget til øvelsen. Rejser StackError, hvis det fejler.

        Det sker først, når sandkassen er væk, for take_back_sandbox kan have brug for dem.
        --rmi local: kun images uden eget navn fra `image:`, altså dem, Compose har bygget.
        """
        finished = self._compose(["down", "--rmi", "local"], TEARDOWN)
        if finished.exit_code != 0:
            reason = proc.last_line(finished.stderr) or "no output"
            raise StackError(f"the built images were not removed: {reason}")
        return f"removed {', '.join(self.built_images)}"

    def take_back_sandbox(self) -> None:
        """Gør os til ejer af alt i sandkassen igen, så det kan slettes.

        En container kører som regel som root, og det, den skriver i sandkassen, ejes så af
        root og kan ikke slettes af os. Docker kan: en engangscontainer fra et af stakkens egne
        images (--pull never: intet bliver hentet) får sandkassen og intet netværk og kører
        `chown` på den. Lykkes det ikke, melder runner.py, at sandkassen ikke kunne fjernes.
        """
        owner = f"{os.getuid()}:{os.getgid()}"
        for image in self.images:
            # Navnet begynder med projektets, så containeren kan findes, hvis den bliver hængende.
            arguments = ["run", "--rm", "--name", f"{self.project}-chown", "--pull", "never"]
            arguments += ["--network", "none", "--user", "0", "--entrypoint", "chown"]
            arguments += ["--volume", f"{self.sandbox}:/sandbox", image, "-R", owner, "/sandbox"]
            try:
                # Mange filer tager tid, så grænsen er den lange og ikke den til hurtige spørgsmål.
                finished = _docker(arguments, TEARDOWN)
            except StackError:
                return  # tiden gik, eller Docker svarer ikke: et image mere ændrer ikke på det
            if finished.exit_code == 0:
                return
            # Ellers har dette image ingen `chown`, og det næste bliver prøvet.


def _docker(
    arguments: list[str], timeout: float, env: dict[str, str] | None = None
) -> proc.Finished:
    """Kør `docker` med de givne argumenter. En fejl fra proc.py bliver til en StackError."""
    try:
        return proc.run(["docker", *arguments], timeout, env)
    except proc.ProcError as error:
        raise StackError(str(error)) from error
