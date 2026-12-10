"""Læser og validerer drill-filen (TOML), der beskriver én øvelse.

Filen er skrevet af et menneske, så alt i den kan være forkert. Pydantic tjekker
typer og felter, og resten af reglerne står som almindelig Python i load_drill().
Alle fejl ender som ConfigError med en besked, brugeren kan rette ud fra.
"""

import tomllib
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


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


class FilesCheckConfig(StrictModel):
    """Et check af, at bestemte filer findes i det, der blev hentet fra en kilde."""

    name: str = Field(min_length=1)
    kind: Literal["files"]
    source: str
    paths: list[str] = Field(min_length=1)


class DrillConfig(StrictModel):
    """Hele drill-filen: et navn, mindst én kilde og mindst ét check."""

    name: str = Field(min_length=1)
    sources: list[LocalSourceConfig] = Field(min_length=1)
    checks: list[FilesCheckConfig] = Field(min_length=1)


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
        source.path = (drill_file.parent / source.path).resolve()

    for check in config.checks:
        if check.source not in source_names:
            raise ConfigError(
                f"{drill_file}: check '{check.name}' uses source '{check.source}', "
                f"which is not defined"
            )
        for path in check.paths:
            if _leaves_folder(path):
                raise ConfigError(
                    f"{drill_file}: check '{check.name}' has path '{path}', "
                    f"which must be relative and stay inside the source"
                )
    return config


def _leaves_folder(path: str) -> bool:
    """Sandt, hvis stien er absolut eller går opad med '..'.

    Sådan en sti ville lade et check lede uden for sandkassen og bestå på en fil,
    der slet ikke kom fra backup'en.
    """
    parts = PurePosixPath(path).parts
    return path.startswith("/") or ".." in parts


def _describe(error: ValidationError) -> str:
    """Lav Pydantics fejl om til én linje pr. fejl: hvor i filen, og hvad der er galt."""
    lines: list[str] = []
    for problem in error.errors():
        location = ".".join(str(part) for part in problem["loc"])
        lines.append(f"  {location}: {problem['msg']}")
    return "\n".join(lines)
