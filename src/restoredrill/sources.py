"""Kilder: de steder, en backup kan hentes fra.

Hver slags kilde er en underklasse af Source med sin egen fetch(). Resten af
programmet kalder kun check_ready() og fetch() og behøver ikke vide, hvilken slags kilde det er.
"""

import json
import os
import shutil
from abc import ABC, abstractmethod
from pathlib import Path

from restoredrill import proc
from restoredrill.config import LocalSourceConfig, ResticSourceConfig, SourceConfig

# Tidsgrænser i sekunder for restic.
QUICK = 300  # at slå en snapshot op og måle den. Et fjernt repository kan være langsomt.
RESTORE = 6 * 60 * 60  # selve gendannelsen: store backups tager timer, men aldrig for evigt

# restics egne exit-koder (se `restic --help`), dem vi kan give en bedre besked for.
RESTIC_NO_REPOSITORY = 10
RESTIC_WRONG_PASSWORD = 12


class SourceError(Exception):
    """Backup'en kunne ikke hentes. Beskeden vises som trinnets resultat, og øvelsen er fejlet."""


class SourceSetupError(Exception):
    """Maskinen kan ikke hente kilden: et program mangler, en miljøvariabel er ikke sat,
    eller der er ikke plads på disken.

    Det er maskinens fejl og ikke backup'ens, så øvelsen gemmes ikke, og programmet slutter med 3.
    """


def make_source(config: SourceConfig) -> "Source":
    """Lav den rigtige slags kilde ud fra drill-filens `kind`."""
    if isinstance(config, LocalSourceConfig):
        return LocalSource(config)
    return ResticSource(config)


class Source(ABC):
    """Fælles forælder for alle kilder. ABC gør, at den ikke selv kan oprettes."""

    def __init__(self, name: str, kind: str) -> None:
        self.name = name
        self.kind = kind

    @abstractmethod
    def check_ready(self) -> None:
        """Rejs SourceSetupError, hvis maskinen ikke kan hente kilden.

        Kaldes for alle kilder, før noget hentes, så en øvelse ikke bruger en time på den
        første kilde og så opdager, at restic mangler til den anden.
        """

    @abstractmethod
    def fetch(self, target: Path) -> str:
        """Hent backup'en ind i mappen `target`, og returnér en kort besked om, hvad der skete.

        Må aldrig ændre noget i selve backup'en. Rejser SourceError, hvis det mislykkes.
        """


class LocalSource(Source):
    """En backup, der ligger som en mappe på maskinen. Den kopieres ind i sandkassen."""

    def __init__(self, config: LocalSourceConfig) -> None:
        super().__init__(config.name, config.kind)
        self.path = config.path

    def check_ready(self) -> None:
        """En mappe kræver intet program. Om den findes, er en del af øvelsen (se fetch)."""

    def fetch(self, target: Path) -> str:
        if not self.path.is_dir():
            raise SourceError(f"backup folder not found: {self.path}")
        try:
            # symlinks=True kopierer et link som et link i stedet for at følge det ud af backup'en.
            shutil.copytree(self.path, target, symlinks=True)
        except shutil.Error as error:
            # copytree fortsætter efter en fejl og samler dem alle i en liste af
            # (fra, til, årsag). Vi viser antallet og den første årsag.
            reasons = [str(reason) for _, _, reason in error.args[0]]
            raise SourceError(
                f"could not copy {len(reasons)} item(s) from {self.path}: {reasons[0]}"
            ) from error
        except OSError as error:
            raise SourceError(f"could not copy {self.path}: {error}") from error
        file_count = sum(1 for path in target.rglob("*") if path.is_file())
        return f"copied {file_count} file(s) from {self.path}"


class ResticSource(Source):
    """En backup i et restic-repository. Den nyeste (eller en valgt) snapshot gendannes.

    restic køres kun med `snapshots`, `stats` og `restore`, og altid med `--no-lock`, så
    øvelsen ikke skriver noget i repository'et og virker på en skrivebeskyttet mount.
    `--no-cache`, fordi en rigtig gendannelse på en ny maskine heller ikke har en cache.
    """

    def __init__(self, config: ResticSourceConfig) -> None:
        super().__init__(config.name, config.kind)
        self.repository = config.repository
        self.password_env = config.password_env
        self.snapshot = config.snapshot
        self.path = config.path

    def check_ready(self) -> None:
        """restic skal være installeret, og miljøvariablen med adgangskoden skal være sat."""
        if shutil.which("restic") is None:
            raise SourceSetupError(
                f"source '{self.name}' needs restic, but restic is not installed (not on PATH)"
            )
        if not os.environ.get(self.password_env):
            raise SourceSetupError(
                f"source '{self.name}': the environment variable {self.password_env} "
                f"is not set or is empty; it must hold the repository password"
            )

    def fetch(self, target: Path) -> str:
        snapshot = self._find_snapshot()
        needed = self._restore_size(snapshot["id"])
        free = shutil.disk_usage(target.parent).free
        if needed > free:
            # Hellere stoppe nu end at fylde disken halvvejs gennem gendannelsen.
            raise SourceSetupError(
                f"not enough free disk space for source '{self.name}': the snapshot needs "
                f"{needed:,} bytes, and {target.parent} has {free:,} bytes free"
            )
        # <id>:<mappe> gendanner kun den mappe, og dens indhold lander direkte i `target`.
        self._restic(["restore", f"{snapshot['id']}:{self.path}", "--target", str(target)], RESTORE)
        file_count = sum(1 for path in target.rglob("*") if path.is_file())
        return (
            f"restored {file_count} file(s) from snapshot {snapshot['short_id']} "
            f"({snapshot['time'][:16].replace('T', ' ')} UTC) in {self.repository}"
        )

    def _find_snapshot(self) -> dict[str, str]:
        """Slå snapshotten op én gang, så resten af øvelsen bruger dens faste id.

        Ellers kunne en ny backup, der bliver færdig midt i øvelsen, gøre "latest" til en
        anden snapshot mellem målingen og gendannelsen.
        """
        output = self._restic(["snapshots", "--json", self.snapshot], QUICK)
        found = json.loads(output)
        if not found:
            # restic skriver en tom liste og exit-kode 0, når intet passer.
            raise SourceError(f"no snapshot '{self.snapshot}' in {self.repository}")
        return found[-1]

    def _restore_size(self, snapshot_id: str) -> int:
        """Hvor mange bytes snapshotten fylder, når den er gendannet.

        restic kan kun måle en hel snapshot og ikke én mappe i den, så tallet er for den hele.
        Det er et loft: er der plads til hele snapshotten, er der også plads til en del af den.
        """
        output = self._restic(["stats", "--json", "--mode", "restore-size", snapshot_id], QUICK)
        return json.loads(output)["total_size"]

    def _restic(self, arguments: list[str], timeout: float) -> str:
        """Kør én restic-kommando mod repository'et og returnér det, den skrev på stdout."""
        password = os.environ.get(self.password_env, "")
        command = ["restic", "--repo", self.repository, "--no-lock", "--no-cache", *arguments]
        # Adgangskoden går gennem miljøet: en kommandolinje kan alle på maskinen se med `ps`.
        # De tomme variabler slår brugerens egne restic-indstillinger fra, som ellers ville
        # vinde over vores adgangskode eller vores repository.
        env = {
            "RESTIC_PASSWORD": password,
            "RESTIC_PASSWORD_FILE": "",
            "RESTIC_PASSWORD_COMMAND": "",
            "RESTIC_REPOSITORY_FILE": "",
        }
        try:
            finished = proc.run(command, timeout, env)
        except proc.ProcError as error:
            raise SourceError(_hide(str(error), password)) from error
        if finished.exit_code == RESTIC_WRONG_PASSWORD:
            raise SourceError(
                f"wrong password for {self.repository} (from the variable {self.password_env})"
            )
        if finished.exit_code == RESTIC_NO_REPOSITORY:
            raise SourceError(f"no restic repository at {self.repository}")
        if finished.exit_code != 0:
            details = finished.stderr.strip() or f"exit code {finished.exit_code}"
            raise SourceError(f"restic failed: {_hide(details, password)}")
        return finished.stdout


def _hide(text: str, password: str) -> str:
    """Byt adgangskoden ud med *** i en tekst, der skal vises eller gemmes.

    restic skriver den ikke selv, men en besked fra et program kan vi ikke styre, og
    adgangskoden må aldrig stå i terminalen, i en logfil eller i historikken.
    """
    if password == "":
        return text
    return text.replace(password, "***")
