"""Historikken: hver øvelse gemmes i en SQLite-fil, så man kan se, hvad der skete hvornår.

SQLite er en hel database i én fil og følger med Python (modulet sqlite3), så der
er ingen server at installere. Én øvelse er én række i `runs` og én række pr. trin i `steps`.
"""

import os
import sqlite3
from pathlib import Path

from restoredrill.results import RunResult

# Skemaets version står i selve databasefilen (PRAGMA user_version). Ændres tabellerne
# i en senere udgave, hæves tallet, og en gammel fil bliver opdaget i stedet for at give
# en uforståelig SQL-fejl midt i en øvelse.
SCHEMA_VERSION = 1

# IF NOT EXISTS gør, at det samme script virker både første gang og alle senere gange.
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id         INTEGER PRIMARY KEY,
    drill      TEXT    NOT NULL,
    started_at TEXT    NOT NULL,
    seconds    REAL    NOT NULL,
    passed     INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS steps (
    id       INTEGER PRIMARY KEY,
    run_id   INTEGER NOT NULL REFERENCES runs (id),
    position INTEGER NOT NULL,
    phase    TEXT    NOT NULL,
    name     TEXT    NOT NULL,
    kind     TEXT    NOT NULL,
    passed   INTEGER NOT NULL,
    message  TEXT    NOT NULL,
    seconds  REAL    NOT NULL
);
"""


def default_db_path() -> Path:
    """Hvor historikken ligger, når brugeren ikke siger andet.

    Miljøvariablen RESTOREDRILL_DB vinder. Ellers bruges den mappe, Linux-programmer
    normalt lægger deres egne data i.
    """
    from_environment = os.environ.get("RESTOREDRILL_DB")
    if from_environment:
        return Path(from_environment)
    return Path.home() / ".local" / "share" / "restoredrill" / "history.db"


class Store:
    """En åben forbindelse til historik-databasen."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        # SQLite håndhæver kun REFERENCES, når man beder om det på hver forbindelse.
        self.connection.execute("PRAGMA foreign_keys = ON")
        # user_version er 0 i en ny fil. Så opretter vi tabellerne og skriver vores version.
        found_version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if found_version == 0:
            self.connection.executescript(SCHEMA)
            self.connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        elif found_version != SCHEMA_VERSION:
            self.connection.close()
            raise sqlite3.DatabaseError(
                f"{path} has history format {found_version}, "
                f"but this version of restoredrill uses format {SCHEMA_VERSION}"
            )

    def save_run(self, result: RunResult) -> int:
        """Gem en øvelse og alle dens trin. Returnerer kørslens id."""
        # `with connection` er én transaktion: enten gemmes kørslen og alle trin, eller intet.
        # Værdierne sendes som ?-parametre, så tekst fra en backup aldrig bliver til SQL.
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO runs (drill, started_at, seconds, passed) VALUES (?, ?, ?, ?)",
                (result.drill, result.started_at, result.seconds, result.passed),
            )
            run_id = cursor.lastrowid
            if run_id is None:  # sker ikke efter en INSERT, men typen tillader None
                raise sqlite3.Error("the database did not return an id for the new run")
            for position, step in enumerate(result.steps):
                self.connection.execute(
                    "INSERT INTO steps"
                    " (run_id, position, phase, name, kind, passed, message, seconds)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        position,
                        step.phase,
                        step.name,
                        step.kind,
                        step.passed,
                        step.message,
                        step.seconds,
                    ),
                )
        return run_id

    def close(self) -> None:
        """Luk forbindelsen til databasen."""
        self.connection.close()
