"""Kilder: de steder, en backup kan hentes fra.

Hver slags kilde er en underklasse af Source med sin egen fetch(). Resten af
programmet kalder kun check_ready() og fetch() og behøver ikke vide, hvilken slags kilde det er.
Undtagelsen er rclone_folder(), som runner.py bruger til at holde sandkassen ude af backup'en.
"""

import json
import os
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from restoredrill import proc
from restoredrill.config import (
    LocalSourceConfig,
    RcloneSourceConfig,
    ResticSourceConfig,
    SourceConfig,
)

# Tidsgrænser i sekunder for restic og rclone.
LOOKUP = 300  # at slå en snapshot op. Et fjernt repository kan være langsomt.
RESTORE = 6 * 60 * 60  # at måle og gendanne: store backups tager timer, men aldrig for evigt
FOLDER_LOOKUP = 60  # at spørge rclone, hvor en remote peger hen (se rclone_folder)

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
    if isinstance(config, RcloneSourceConfig):
        return RcloneSource(config)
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

    def _check_free_space(self, needed: int, folder: Path, what: str) -> None:
        """Stop, før noget hentes, hvis `folder` har mindre fri plads end `needed` bytes.

        Hellere stoppe nu end at fylde disken halvvejs gennem gendannelsen. `what` er
        "restore" eller "copy" og står i beskeden.
        """
        free = shutil.disk_usage(folder).free
        if needed > free:
            raise SourceSetupError(
                f"not enough free disk space for source '{self.name}': the {what} needs "
                f"{needed:,} bytes, and {folder} has {free:,} bytes free"
            )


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
            # Inde i try: en fil, der forsvinder, mens vi måler, er også en fejlet kopiering.
            self._check_free_space(_folder_size(self.path), target.parent, "copy")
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
        file_count = _count_files(target)
        return f"copied {file_count} file(s) from {self.path}"


@dataclass
class Snapshot:
    """Snapshotten, øvelsen gendanner: det fulde id, det korte id og hvornår den blev taget."""

    id: str
    short_id: str
    taken_at: str  # fx "2026-12-15 02:00 UTC"


class ResticSource(Source):
    """En backup i et restic-repository. Den nyeste (eller en valgt) snapshot gendannes.

    restic køres kun med `snapshots` og `restore`, og altid med `--no-lock`, så øvelsen ikke
    skriver noget i repository'et og virker på en skrivebeskyttet mount. `--no-cache`, fordi
    en rigtig gendannelse på en ny maskine heller ikke har en cache.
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
        # <id>:<mappe> gendanner kun den mappe, og dens indhold lander direkte i `target`.
        restore = ["restore", f"{snapshot.id}:{self.path}", "--target", str(target)]
        self._check_free_space(self._restore_size(restore), target.parent, "restore")
        self._restic(restore, RESTORE)
        file_count = _count_files(target)
        return (
            f"restored {file_count} file(s) from snapshot {snapshot.short_id} "
            f"(taken {snapshot.taken_at}) in {self.repository}"
        )

    def _find_snapshot(self) -> Snapshot:
        """Slå snapshotten op én gang, så resten af øvelsen bruger dens faste id.

        Ellers kunne en ny backup, der bliver færdig midt i øvelsen, gøre "latest" til en
        anden snapshot mellem målingen og gendannelsen.
        """
        finished = self._restic(["snapshots", "--json", self.snapshot], LOOKUP)
        found = _parse_json(finished.stdout)
        if not found:
            # restic skriver en tom liste og exit-kode 0, når intet passer, og grunden på stderr.
            reason = _hide(proc.last_line(finished.stderr), os.environ.get(self.password_env, ""))
            raise SourceError(f"no snapshot '{self.snapshot}' in {self.repository}: {reason}")
        try:
            newest = found[-1]
            # restic skriver tiden med backup-maskinens tidszone; i beviset står den i UTC.
            taken_at = datetime.fromisoformat(newest["time"]).astimezone(UTC)
            return Snapshot(
                newest["id"], newest["short_id"], taken_at.strftime("%Y-%m-%d %H:%M UTC")
            )
        except (KeyError, TypeError, ValueError) as error:
            raise SourceError(f"unexpected answer from restic snapshots: {error!r}") from error

    def _restore_size(self, restore: list[str]) -> int:
        """Hvor mange bytes gendannelsen vil fylde.

        Den samme restore-kommando med --dry-run gendanner intet, men regner efter og slutter
        med en opsummering i JSON på sidste linje.
        """
        finished = self._restic([*restore, "--dry-run", "--json"], RESTORE)
        summary = _parse_json(proc.last_line(finished.stdout))
        try:
            return int(summary["total_bytes"])
        except (KeyError, TypeError, ValueError) as error:
            raise SourceError(f"unexpected answer from restic restore: {error!r}") from error

    def _restic(self, arguments: list[str], timeout: float) -> proc.Finished:
        """Kør én restic-kommando mod repository'et. En exit-kode, der ikke er 0, er en fejl."""
        password = os.environ.get(self.password_env, "")
        command = ["restic", "--repo", self.repository, "--no-lock", "--no-cache", *arguments]
        # Adgangskoden går gennem miljøet: en kommandolinje kan alle på maskinen se med `ps`.
        # De tomme variabler slår brugerens egne restic-indstillinger fra, som ellers ville
        # vinde over vores adgangskode og repository eller kun lade os se én maskines backups.
        env = {
            "RESTIC_PASSWORD": password,
            "RESTIC_PASSWORD_FILE": "",
            "RESTIC_PASSWORD_COMMAND": "",
            "RESTIC_REPOSITORY_FILE": "",
            "RESTIC_HOST": "",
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
            details = proc.last_line(finished.stderr) or f"exit code {finished.exit_code}"
            raise SourceError(f"restic failed: {_hide(details, password)}")
        return finished


class RcloneSource(Source):
    """En backup, rclone kan læse. Den kopieres med `rclone copy` fra remoten ind i sandkassen.

    rclone køres kun med `size` og `copy`. Begge læser kun fra remoten: `copy` skriver alene
    i målet, som er sandkassen. Remoterne og deres adgang står i brugerens egen rclone.conf.
    """

    def __init__(self, config: RcloneSourceConfig) -> None:
        super().__init__(config.name, config.kind)
        self.remote = config.remote

    def check_ready(self) -> None:
        """rclone skal være installeret. Om remoten findes, er en del af øvelsen (se fetch)."""
        if shutil.which("rclone") is None:
            raise SourceSetupError(
                f"source '{self.name}' needs rclone, but rclone is not installed (not on PATH)"
            )

    def fetch(self, target: Path) -> str:
        self._check_free_space(self._size(), target.parent, "copy")
        self._rclone(["copy", self.remote, str(target)], RESTORE)
        file_count = _count_files(target)
        if file_count == 0:
            # rclone kopierer en tom mappe uden fejl og laver ikke engang målet. En backup uden
            # filer er ikke en backup, og checkene bagefter ville fejle med en uklar grund.
            raise SourceError(f"no files at {self.remote}")
        return f"copied {file_count} file(s) from {self.remote}"

    def _size(self) -> int:
        """Hvor mange bytes der ligger på remoten. `rclone size --json` svarer med ét objekt."""
        finished = self._rclone(["size", "--json", self.remote], LOOKUP)
        try:
            return int(json.loads(finished.stdout)["bytes"])
        except (KeyError, TypeError, ValueError) as error:
            raise SourceError(f"unexpected answer from rclone size: {error!r}") from error

    def _rclone(self, arguments: list[str], timeout: float) -> proc.Finished:
        """Kør én rclone-kommando. En exit-kode, der ikke er 0, er en fejlet hentning."""
        try:
            finished = proc.run(["rclone", *arguments], timeout)
        except proc.ProcError as error:
            raise SourceError(str(error)) from error
        if finished.exit_code != 0:
            details = proc.last_line(finished.stderr) or f"exit code {finished.exit_code}"
            raise SourceError(f"rclone could not read {self.remote}: {details}")
        return finished


def rclone_folder(remote: str) -> Path | None:
    """Mappen på maskinen, en rclone-remote peger på, eller None, hvis den ikke er en mappe her.

    `rclone backend features` svarer med remotens rod og en beskrivelse, også gennem en
    alias-remote. Er remoten på en anden maskine, spørger rclone den. Svarer den ikke inden
    for et minut, ved vi det ikke, og så må hentningen selv melde fejlen.
    """
    try:
        finished = proc.run(["rclone", "backend", "features", remote], FOLDER_LOOKUP)
        answer: Any = json.loads(finished.stdout) if finished.exit_code == 0 else {}
        if not str(answer["String"]).startswith("Local file system at "):
            return None
        return Path(answer["Root"])
    except (proc.ProcError, ValueError, KeyError, TypeError):
        return None


def _parse_json(text: str) -> Any:
    """Læs restics JSON-svar. Noget andet end JSON bliver til et fejlet trin, ikke et nedbrud."""
    try:
        return json.loads(text)
    except ValueError as error:
        raise SourceError(f"unexpected answer from restic: {error}") from error


def _count_files(folder: Path) -> int:
    """Antallet af filer i en mappe og alle dens undermapper."""
    return sum(1 for path in folder.rglob("*") if path.is_file())


def _folder_size(folder: Path) -> int:
    """Antal bytes i en mappe og alle dens undermapper.

    Et link tæller som selve linket (lstat), også et link til en mappe: copytree kopierer
    det som et link. En mappe selv tæller ikke med.
    """
    return sum(
        path.lstat().st_size for path in folder.rglob("*") if path.is_symlink() or not path.is_dir()
    )


def _hide(text: str, password: str) -> str:
    """Byt adgangskoden ud med *** i en tekst, der skal vises eller gemmes.

    restic skriver den ikke selv, men en besked fra et program kan vi ikke styre, og
    adgangskoden må aldrig stå i terminalen, i en logfil eller i historikken.
    """
    if password == "":
        return text
    return text.replace(password, "***")
