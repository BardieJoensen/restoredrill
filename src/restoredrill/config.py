"""Læser og validerer drill-filen (TOML), der beskriver én øvelse.

Filen er skrevet af et menneske, så alt i den kan være forkert. Pydantic tjekker
typer og felter, og resten af reglerne står som almindelig Python i load_drill().
Alle fejl ender som ConfigError med en besked, brugeren kan rette ud fra.
"""

import re
import tomllib
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class ConfigError(Exception):
    """Brugerens opsætning er forkert: drill-filen eller en mappe, der er valgt til øvelsen."""


class StrictModel(BaseModel):
    """Fælles forælder: et felt, vi ikke kender, er en fejl og bliver ikke stille ignoreret.

    Uden extra="forbid" ville en stavefejl som `pahts` give et check uden stier.
    """

    model_config = ConfigDict(extra="forbid")


class LocalSourceConfig(StrictModel):
    """En backup, der ligger som en almindelig mappe på maskinen."""

    name: str = Field(min_length=1)
    kind: Literal["local"]
    path: Path


class ResticSourceConfig(StrictModel):
    """En backup i et restic-repository. Adgangskoden står i en miljøvariabel, ikke i filen."""

    name: str = Field(min_length=1)
    kind: Literal["restic"]
    # En mappe på maskinen eller en restic-adresse som sftp:… eller s3:…, sendt videre som den er.
    repository: str = Field(min_length=1)
    # Navnet på miljøvariablen med adgangskoden. Selve adgangskoden står aldrig i drill-filen.
    password_env: str = Field(pattern="^[A-Za-z_][A-Za-z0-9_]*$")
    # "latest" eller et snapshot-id (hex). Ikke andet: teksten sendes til restic som argument,
    # og fx "--no-lock=false" ville ellers blive læst som en indstilling.
    snapshot: str = Field(default="latest", pattern="^(latest|[0-9a-f]{8,64})$")
    # Mappen i snapshotten, der skal gendannes. "/" er hele snapshotten.
    path: str = Field(default="/", pattern="^/")


class RcloneSourceConfig(StrictModel):
    """En backup, rclone kan læse: en kopi på en NAS, i skyen eller et andet sted."""

    name: str = Field(min_length=1)
    kind: Literal["rclone"]
    # "<remote>:<sti>", hvor remoten står i brugerens rclone.conf. Navnet må ikke begynde med
    # "-": teksten sendes til rclone som argument og ville ellers blive læst som en indstilling.
    # Kolonet skal med; uden det læser rclone teksten som en mappe på maskinen (brug "local").
    remote: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.+@ -]*:[^\n]*$")


# En kilde er én af tre slags, valgt ud fra feltet `kind` (se CheckConfig nedenfor).
SourceConfig = Annotated[
    LocalSourceConfig | ResticSourceConfig | RcloneSourceConfig, Field(discriminator="kind")
]


class FilesCheckConfig(StrictModel):
    """Et check af, at bestemte filer findes i det, der blev hentet fra en kilde."""

    name: str = Field(min_length=1)
    kind: Literal["files"]
    source: str
    paths: list[str] = Field(min_length=1)


class HashCheckConfig(StrictModel):
    """Et check af, at bestemte filer har præcis det indhold, de skal have (SHA-256).

    Typisk en fil, der aldrig ændrer sig i driften. Den beviser, at backup'en gav de samme
    bytes tilbage, og ikke bare en fil med det rigtige navn.
    """

    name: str = Field(min_length=1)
    kind: Literal["hash"]
    source: str
    # Sti i kilden -> den forventede SHA-256 som 64 hex-tegn (det, `sha256sum` skriver).
    files: dict[str, Annotated[str, Field(pattern="^[0-9a-fA-F]{64}$")]] = Field(min_length=1)


class SqliteCheckConfig(StrictModel):
    """Et check af en SQLite-database i det gendannede data: er den hel, og har den data?"""

    name: str = Field(min_length=1)
    kind: Literal["sqlite"]
    source: str
    path: str  # databasefilen, relativt til kildens mappe
    # Tabel -> det mindste antal rækker, den skal have. Tom: kun databasens integritet tjekkes.
    min_rows: dict[str, Annotated[int, Field(ge=0)]] = {}


class HttpCheckConfig(StrictModel):
    """Et check af, at en tjeneste i stakken svarer på HTTP med den forventede status."""

    name: str = Field(min_length=1)
    kind: Literal["http"]
    service: str = Field(min_length=1)  # tjenestens navn i Compose-filen
    port: int = Field(default=80, gt=0, lt=65536)
    path: str = Field(default="/", pattern="^/")  # skal begynde med en skråstreg
    expect_status: int = 200
    contains: str | None = None  # tekst, der skal stå i svaret. None: kun status tjekkes
    timeout_seconds: float = Field(default=10, gt=0)


class ExecCheckConfig(StrictModel):
    """Et check, der kører en kommando inde i en af stakkens containere.

    Det dækker fx "hvor mange rækker er der i tabellen?" i en hvilken som helst database.
    """

    name: str = Field(min_length=1)
    kind: Literal["exec"]
    service: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)  # programmet og dets argumenter, ét pr. element
    expect_stdout: str | None = None  # None: det er nok, at kommandoen slutter med exit-kode 0
    timeout_seconds: float = Field(default=30, gt=0)


class StackConfig(StrictModel):
    """Tjenestens Compose-fil, som startes isoleret oven på det gendannede data."""

    compose_file: Path
    timeout_seconds: int = Field(default=120, gt=0)  # så længe må stakken være om at blive klar


class NotifyConfig(StrictModel):
    """Hvor en alarm sendes hen efter øvelsen: et emne på en ntfy-server."""

    # Serveren og emnet, fx https://ntfy.sh/mine-drills. Ingen bruger eller adgangskode i adressen.
    url: str = Field(pattern=r"^https?://[^/@\s]+/\S+$")
    on: Literal["failure", "always"] = "failure"  # "always": også en besked, når den består
    # Navnet på miljøvariablen med et adgangstoken, hvis emnet er beskyttet. Ikke selve tokenet.
    token_env: str | None = Field(default=None, pattern="^[A-Za-z_][A-Za-z0-9_]*$")

    @field_validator("url")
    @classmethod
    def _httpx_can_read(cls, url: str) -> str:
        """Mønsteret tjekker formen; httpx, der skal sende alarmen, tjekker resten, fx porten.

        Ellers ville en adresse som http://host:abc/emne først give en fejl efter øvelsen.
        """
        try:
            httpx.URL(url)
        except httpx.InvalidURL as error:
            raise ValueError(f"not a valid address: {error}") from error
        return url


# Et check er én af slagsene. discriminator="kind" får Pydantic til at vælge model ud fra
# feltet `kind`, så en fejl i et http-check ikke også bliver meldt som en fejl i de andre.
CheckConfig = Annotated[
    FilesCheckConfig | HashCheckConfig | SqliteCheckConfig | HttpCheckConfig | ExecCheckConfig,
    Field(discriminator="kind"),
]

# De checks, der kigger på filerne i én kilde, og som derfor har feltet `source`.
DataCheckConfig = FilesCheckConfig | HashCheckConfig | SqliteCheckConfig


class DrillConfig(StrictModel):
    """Hele drill-filen: et navn, mindst én kilde, måske en stak, og mindst ét check."""

    name: str = Field(min_length=1)
    sources: list[SourceConfig] = Field(min_length=1)
    stack: StackConfig | None = None
    checks: list[CheckConfig] = Field(min_length=1)
    notify: NotifyConfig | None = None


def load_drill(drill_file: Path) -> DrillConfig:
    """Læs drill-filen og returnér en valideret DrillConfig, eller rejs ConfigError."""
    try:
        with drill_file.open("rb") as file:  # tomllib kræver, at filen åbnes binært
            data = tomllib.load(file)
    except OSError as error:
        raise ConfigError(f"cannot read drill file {drill_file}: {error.strerror}") from error
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        # UnicodeDecodeError: filen er ikke tekst i UTF-8, som TOML kræver.
        raise ConfigError(f"{drill_file} is not valid TOML: {error}") from error

    try:
        config = DrillConfig.model_validate(data)
    except ValidationError as error:
        raise ConfigError(f"{drill_file} is not a valid drill file:\n{_describe(error)}") from error

    source_names = [source.name for source in config.sources]
    for name in source_names:
        if source_names.count(name) > 1:
            raise ConfigError(f"{drill_file}: two sources are named '{name}'")
        if name != Path(name).name or name in (".", ".."):
            # Navnet bliver til en mappe i sandkassen, så det må ikke kunne pege ud af den.
            raise ConfigError(f"{drill_file}: source name '{name}' must be a plain folder name")

    for source in config.sources:
        # En relativ sti regnes fra drill-filens mappe, ikke fra der, hvor kommandoen køres.
        # Så virker den samme fil fra cron, fra en anden mappe og i en test.
        if isinstance(source, LocalSourceConfig):
            source.path = (drill_file.parent / source.path).resolve()
            continue
        if not isinstance(source, ResticSourceConfig):
            continue  # en rclone-remote slås op i rclone.conf og har ingen sti at rette
        if PASSWORD_IN_URL.search(source.repository):
            raise ConfigError(
                f"{drill_file}: source '{source.name}' has a password in its repository address; "
                f"put it in the environment instead (for rest: RESTIC_REST_PASSWORD)"
            )
        folder = restic_folder(source.repository)
        if folder is not None:
            source.repository = str((drill_file.parent / folder).resolve())

    if config.stack is not None:
        config.stack.compose_file = (drill_file.parent / config.stack.compose_file).resolve()
        if not config.stack.compose_file.is_file():
            raise ConfigError(f"{drill_file}: compose file {config.stack.compose_file} not found")

    for check in config.checks:
        if isinstance(check, FilesCheckConfig | HashCheckConfig | SqliteCheckConfig):
            _check_data_check(drill_file, check, source_names)
        elif config.stack is None:
            # http og exec spørger en kørende tjeneste, og uden en stak er der ingen at spørge.
            raise ConfigError(
                f"{drill_file}: check '{check.name}' is of kind '{check.kind}', "
                f"which needs a [stack] section"
            )
    return config


# restics slags repositories, der ikke er en mappe på denne maskine (se `restic help init`).
REMOTE_PREFIXES = ("sftp:", "rest:", "s3:", "b2:", "azure:", "gs:", "swift:", "rclone:")

# "://bruger:adgangskode@" i en adresse, fx rest:https://drill:hemmelig@backup.example/.
PASSWORD_IN_URL = re.compile(r"://[^/@]*:[^/@]*@")


def restic_folder(repository: str) -> Path | None:
    """Mappen, et restic-repository ligger i på denne maskine, eller None, hvis det er fjernt.

    "local:/srv/repo" og "/srv/repo" er den samme mappe. Et kolon alene gør ikke en sti fjern,
    så kun restics egne forstavelser for fjerne repositories tæller.
    """
    if repository.startswith(REMOTE_PREFIXES):
        return None
    return Path(repository.removeprefix("local:"))


def _check_data_check(drill_file: Path, check: DataCheckConfig, source_names: list[str]) -> None:
    """Et check af filer skal pege på en kilde, der findes, og på stier inde i den."""
    if check.source not in source_names:
        raise ConfigError(
            f"{drill_file}: check '{check.name}' uses source '{check.source}', which is not defined"
        )
    if isinstance(check, FilesCheckConfig):
        paths = check.paths
    elif isinstance(check, HashCheckConfig):
        paths = list(check.files)  # nøglerne: stierne
    else:
        paths = [check.path]
    for path in paths:
        if _leaves_folder(path):
            raise ConfigError(
                f"{drill_file}: check '{check.name}' has path '{path}', "
                f"which must be relative and stay inside the source"
            )


def _leaves_folder(path: str) -> bool:
    """Sandt, hvis stien er absolut eller går opad med '..'.

    Sådan en sti ville lade et check lede uden for sandkassen og bestå på en fil,
    der slet ikke kom fra backup'en.
    """
    parts = PurePosixPath(path).parts
    # Et nul-tegn kan ikke stå i et filnavn og ville få Python til at stoppe med en fejl.
    return path.startswith("/") or ".." in parts or "\0" in path


def _describe(error: ValidationError) -> str:
    """Lav Pydantics fejl om til én linje pr. fejl: hvor i filen, og hvad der er galt."""
    lines: list[str] = []
    for problem in error.errors():
        location = ".".join(str(part) for part in problem["loc"])
        lines.append(f"  {location}: {problem['msg']}")
    return "\n".join(lines)
