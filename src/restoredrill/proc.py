"""Den ene indgang til programmer uden for Python (docker, restic og rclone).

Alle steder, der skal køre et program, kalder run() her. Så er der ét sted, der sørger for,
at kommandoen har en tidsgrænse, at dens output bliver gemt i stedet for at ryge i terminalen,
og at "programmet findes ikke" og "det blev aldrig færdigt" bliver til én slags fejl.
"""

import os
import subprocess
from dataclasses import dataclass


class ProcError(Exception):
    """Programmet kunne ikke startes, eller det blev ikke færdigt inden for tidsgrænsen."""


@dataclass
class Finished:
    """Det, et program efterlod: exit-koden og det, det skrev på stdout og stderr."""

    exit_code: int
    stdout: str
    stderr: str


def run(command: list[str], timeout: float, env: dict[str, str] | None = None) -> Finished:
    """Kør `command`, vent højst `timeout` sekunder, og returnér exit-kode og output.

    `env` er ekstra miljøvariabler oven i dem, vi selv har. En exit-kode, der ikke er 0,
    er ikke en fejl her: det er den, der kalder, der ved, hvad koden betyder.
    """
    environment = dict(os.environ)
    if env is not None:
        environment.update(env)
    try:
        completed = subprocess.run(
            command,  # en liste og ikke en tekst: ingen shell, så intet i den bliver fortolket
            env=environment,
            timeout=timeout,  # når tiden er gået, slår subprocess selv programmet ihjel
            capture_output=True,
            text=True,
            errors="replace",  # bytes, der ikke er gyldig tekst, bliver til "?" og ikke en fejl
            stdin=subprocess.DEVNULL,  # programmet må ikke sidde og vente på tastaturet
            # Egen session: Ctrl+C i terminalen rammer så kun os og ikke også programmet,
            # og det er os, der bestemmer, hvad der skal ryddes op, og hvornår.
            start_new_session=True,
        )
    except subprocess.TimeoutExpired as error:
        name = " ".join(command[:3])
        raise ProcError(f"{name} did not finish within {timeout:g} s") from error
    except OSError as error:
        # Fx FileNotFoundError, når programmet ikke er installeret.
        raise ProcError(f"cannot run {command[0]}: {error.strerror}") from error
    return Finished(completed.returncode, completed.stdout, completed.stderr)


def last_line(text: str) -> str:
    """Den sidste linje med indhold, eller "" hvis der ingen er.

    docker, restic og rclone skriver forløbet først og selve fejlen til sidst, så det er den
    sidste linje, brugeren skal se.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""
