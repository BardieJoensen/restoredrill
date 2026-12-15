"""Tester de checks, der undersøger indholdet af det gendannede data: hash og SQLite."""

import hashlib
import shutil
import sqlite3
from pathlib import Path

from restoredrill.checks import HashCheck, SqliteCheck
from restoredrill.config import HashCheckConfig, SqliteCheckConfig

CONTENT = b"the restored file\n"
CONTENT_SHA256 = hashlib.sha256(CONTENT).hexdigest()


def make_hash_check(sandbox: Path, files: dict[str, str]) -> HashCheck:
    """Byg et hash-check for kilden "data" i sandkassen."""
    config = HashCheckConfig(name="hashes", kind="hash", source="data", files=files)
    return HashCheck(config, sandbox)


def write_file(sandbox: Path, name: str, content: bytes = CONTENT) -> Path:
    """Læg en fil i kilden "data" i sandkassen."""
    file = sandbox / "data" / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return file


def test_hash_passes_when_the_file_is_unchanged(tmp_path: Path) -> None:
    write_file(tmp_path, "a.txt")

    outcome = make_hash_check(tmp_path, {"a.txt": CONTENT_SHA256}).run()

    assert outcome.passed, outcome.message


def test_hash_accepts_upper_case_hex(tmp_path: Path) -> None:
    write_file(tmp_path, "a.txt")

    outcome = make_hash_check(tmp_path, {"a.txt": CONTENT_SHA256.upper()}).run()

    assert outcome.passed, outcome.message


def test_hash_fails_when_one_byte_changed(tmp_path: Path) -> None:
    write_file(tmp_path, "a.txt", b"the restored file!\n")

    outcome = make_hash_check(tmp_path, {"a.txt": CONTENT_SHA256}).run()

    assert not outcome.passed
    assert "a.txt" in outcome.message
    assert "SHA-256" in outcome.message


def test_hash_fails_when_the_file_is_missing(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()

    outcome = make_hash_check(tmp_path, {"a.txt": CONTENT_SHA256}).run()

    assert not outcome.passed
    assert "a.txt: missing" in outcome.message


def test_hash_does_not_follow_a_link_out_of_the_restored_data(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_bytes(CONTENT)  # samme indhold: kun linket afslører, at den ikke kom med
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").symlink_to(outside)

    outcome = make_hash_check(tmp_path, {"a.txt": CONTENT_SHA256}).run()

    assert not outcome.passed
    assert "outside the restored data" in outcome.message


def make_database(file: Path, rows: int) -> None:
    """Lav en SQLite-database med tabellen `notes` og `rows` rækker."""
    file.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(file)
    connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
    connection.executemany(
        "INSERT INTO notes (body) VALUES (?)", [(f"note {n} " * 50,) for n in range(rows)]
    )
    connection.commit()
    connection.close()


def make_sqlite_check(sandbox: Path, min_rows: dict[str, int] | None = None) -> SqliteCheck:
    """Byg et sqlite-check af data/app.sqlite i sandkassen."""
    config = SqliteCheckConfig(
        name="database", kind="sqlite", source="data", path="app.sqlite", min_rows=min_rows or {}
    )
    return SqliteCheck(config, sandbox)


def test_sqlite_passes_on_a_sound_database_with_enough_rows(tmp_path: Path) -> None:
    make_database(tmp_path / "data" / "app.sqlite", rows=30)

    outcome = make_sqlite_check(tmp_path, {"notes": 25}).run()

    assert outcome.passed, outcome.message
    assert "notes: 30 rows" in outcome.message


def test_sqlite_fails_when_a_table_has_too_few_rows(tmp_path: Path) -> None:
    make_database(tmp_path / "data" / "app.sqlite", rows=3)

    outcome = make_sqlite_check(tmp_path, {"notes": 25}).run()

    assert not outcome.passed
    assert "notes has 3 rows, expected at least 25" in outcome.message


def test_sqlite_fails_when_a_table_is_missing(tmp_path: Path) -> None:
    make_database(tmp_path / "data" / "app.sqlite", rows=3)

    outcome = make_sqlite_check(tmp_path, {"users": 1}).run()

    assert not outcome.passed
    assert "table users is missing" in outcome.message


def test_sqlite_fails_on_a_corrupt_database(tmp_path: Path) -> None:
    database = tmp_path / "data" / "app.sqlite"
    make_database(database, rows=200)
    data = bytearray(database.read_bytes())
    # Overskriv midten af filen: siderne med rækkerne bliver ulæselige, men filens hoved
    # er intakt, så filen stadig ligner en SQLite-database.
    middle = len(data) // 2
    data[middle : middle + 4096] = b"\xff" * 4096
    database.write_bytes(bytes(data))

    outcome = make_sqlite_check(tmp_path).run()

    assert not outcome.passed
    assert "app.sqlite" in outcome.message


def test_sqlite_fails_on_a_file_that_is_not_a_database(tmp_path: Path) -> None:
    write_file(tmp_path, "app.sqlite", b"just some text, not a database\n" * 10)

    outcome = make_sqlite_check(tmp_path).run()

    assert not outcome.passed
    assert "not a database" in outcome.message


def test_sqlite_fails_when_the_database_is_missing(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()

    outcome = make_sqlite_check(tmp_path).run()

    assert not outcome.passed
    assert "app.sqlite: missing" in outcome.message


def test_sqlite_does_not_change_the_database(tmp_path: Path) -> None:
    database = tmp_path / "data" / "app.sqlite"
    make_database(database, rows=30)
    before = hashlib.sha256(database.read_bytes()).hexdigest()

    make_sqlite_check(tmp_path, {"notes": 1}).run()

    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
    assert sorted(path.name for path in database.parent.iterdir()) == ["app.sqlite"]


def test_sqlite_table_names_are_not_sql(tmp_path: Path) -> None:
    make_database(tmp_path / "data" / "app.sqlite", rows=3)

    outcome = make_sqlite_check(tmp_path, {'notes"; DROP TABLE notes; --': 1}).run()

    assert not outcome.passed
    assert "is missing" in outcome.message
    assert make_sqlite_check(tmp_path, {"notes": 3}).run().passed


def test_sqlite_leaves_a_wal_database_untouched_and_counts_its_wal(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    writer = sqlite3.connect(folder / "app.sqlite")
    writer.execute("PRAGMA journal_mode = WAL")
    writer.execute("PRAGMA wal_autocheckpoint = 0")  # rækkerne bliver i -wal-filen
    writer.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY)")
    writer.executemany("INSERT INTO notes DEFAULT VALUES", [()] * 30)
    writer.commit()
    # Som en backup taget af en kørende app: databasen og dens -wal-fil, kopieret uden at lukke.
    copy = tmp_path / "copy"
    copy.mkdir()
    for name in ["app.sqlite", "app.sqlite-wal"]:
        (copy / name).write_bytes((folder / name).read_bytes())
    writer.close()
    shutil.rmtree(folder)
    copy.rename(folder)
    before = {path.name: path.read_bytes() for path in folder.iterdir()}

    outcome = make_sqlite_check(tmp_path, {"notes": 30}).run()

    assert outcome.passed, outcome.message
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["data"]  # ingen kopi tilbage


def test_sqlite_fails_on_an_empty_file(tmp_path: Path) -> None:
    write_file(tmp_path, "app.sqlite", b"")

    outcome = make_sqlite_check(tmp_path).run()

    assert not outcome.passed
    assert "no tables" in outcome.message


def test_sqlite_table_names_ignore_case_like_sqlite_does(tmp_path: Path) -> None:
    make_database(tmp_path / "data" / "app.sqlite", rows=3)

    assert make_sqlite_check(tmp_path, {"Notes": 3}).run().passed
