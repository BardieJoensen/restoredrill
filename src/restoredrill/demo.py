"""Den indbyggede demo: en øvelse, der kan køres på enhver Linux-maskine med Docker.

Demoen bygger en lille backup af en note-app i en midlertidig mappe (en side, en fil, der
aldrig ændrer sig, og en SQLite-database) og kører så den medfølgende drill-fil på den.
Med --break bliver backup'en ødelagt først, så man kan se, hvordan en fejlet øvelse ser ud.
"""

import sqlite3
from pathlib import Path

# Drill-filen, Compose-filen og backup'ens tekstfiler ligger ved siden af denne fil og følger
# med, når pakken installeres.
DEMO_FILES = Path(__file__).parent / "demo_files"
FILES = ["drill.toml", "compose.yml", "backup/index.html", "backup/uploads/welcome.txt"]
NOTE_COUNT = 25  # drill-filen kræver mindst 20, så en hel database består

# De måder, backup'en kan ødelægges på: navnet til --break og en forklaring til --help.
BREAKS = {
    "database": "remove the database from the backup",
    "file": "change one byte in a file whose SHA-256 is checked",
}


def build_demo(folder: Path, break_part: str | None) -> Path:
    """Byg demoens backup og drill-fil i `folder`, og returnér stien til drill-filen."""
    for name in FILES:
        # Kun indholdet kopieres. En installeret pakke kan være skrivebeskyttet, og de
        # rettigheder må demoens filer ikke arve: --break skal kunne ændre dem.
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((DEMO_FILES / name).read_bytes())
    backup = folder / "backup"
    _make_database(backup / "notes.sqlite")
    if break_part == "database":
        (backup / "notes.sqlite").unlink()
    elif break_part == "file":
        upload = backup / "uploads" / "welcome.txt"
        upload.write_text(upload.read_text().replace("Welcome", "welcome"))
    return folder / "drill.toml"


def _make_database(file: Path) -> None:
    """Lav note-appens database med NOTE_COUNT noter.

    Den laves her og ligger ikke som fil i pakken: en database er binær, og her kan man
    læse præcis, hvad der står i den.
    """
    connection = sqlite3.connect(file)
    with connection:  # én transaktion: tabellen og alle rækkerne, eller intet
        connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
        for number in range(1, NOTE_COUNT + 1):
            connection.execute("INSERT INTO notes (title) VALUES (?)", (f"Note {number}",))
    connection.close()
