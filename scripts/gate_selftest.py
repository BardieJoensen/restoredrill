"""Beviser, at kvalitetsporten kan fejle.

En port, der kun har set god kode, kan man ikke skelne fra en port, der altid siger ja.
Derfor laver dette script en kopi af projektet, lægger én kendt fejl ind ad gangen
og kræver, at scripts/gate.sh bliver rød, og at den bliver rød af den rigtige grund.

Kør: uv run python scripts/gate_selftest.py
"""

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Mapper, der ikke skal med i kopien: de er store, og uv laver dem selv igen.
SKIP = shutil.ignore_patterns(".git", ".venv", "__pycache__", ".ruff_cache", ".pytest_cache")


@dataclass
class Defect:
    """Én kendt fejl: hvilken fil, hvilken tekst der byttes ud, og hvad porten skal sige."""

    name: str
    file: str
    old: str  # teksten, der erstattes. Tom betyder: tilføj `new` sidst i filen.
    new: str
    tier: str  # "1" eller "all": hvor meget af porten der skal køres
    expect: str  # tekst, der skal stå i portens output, så vi ved, den fejlede af den rigtige grund


DEFECTS = [
    Defect(
        name="unused import",
        file="src/restoredrill/checks.py",
        old="",
        new="import colorsys\n",
        tier="1",
        expect="F401",
    ),
    Defect(
        name="type error",
        file="src/restoredrill/results.py",
        old="",
        new='\n\ndef broken() -> int:\n    return "not a number"\n',
        tier="1",
        expect="reportReturnType",
    ),
    Defect(
        name="files check that always passes",
        file="src/restoredrill/checks.py",
        # Kun files-checket har netop disse to linjer efter hinanden (hash-checket har en
        # linje imellem), så fejlen rammer det rigtige check.
        old="problem = _file_problem(root, path)\n            if problem is not None:",
        new="problem = _file_problem(root, path)\n            if False:",
        tier="1",
        expect="test_fails_and_names_every_missing_file",
    ),
    Defect(
        name="unformatted code",
        file="src/restoredrill/results.py",
        old="",
        new="\n\nunformatted   =   1\n",
        tier="1",
        expect="would be reformatted",
    ),
    Defect(
        name="skipped test",
        file="tests/test_checks.py",
        old="def test_a_folder_does_not_count_as_a_file",
        new='@pytest.mark.skip(reason="selftest")\ndef test_a_folder_does_not_count_as_a_file',
        tier="1",
        expect="skip markers are not allowed",
    ),
    Defect(
        name="files check follows a link out of the sandbox",
        file="src/restoredrill/checks.py",
        old="if not real_file.is_relative_to(root):",
        new="if False:",
        tier="1",
        expect="test_a_link_out_of_the_restored_data_does_not_count",
    ),
    Defect(
        name="sandbox left behind when a folder is read-only",
        file="src/restoredrill/runner.py",
        # Kun det første af de to kald: det andet sker kun efter en stak.
        old="    _unlock_folders(sandbox)\n    shutil.rmtree(sandbox, ignore_errors=True)\n    if",
        new="    shutil.rmtree(sandbox, ignore_errors=True)\n    if",
        tier="1",
        expect="test_sandbox_with_a_read_only_folder_is_still_removed",
    ),
    Defect(
        name="compose file that publishes a port is accepted",
        file="src/restoredrill/stack.py",
        old='if service.get("ports"):',
        new="if False:",
        tier="1",
        expect="test_validator_refuses[published port]",
    ),
    Defect(
        name="a secret in the output: restic's output is shown unmasked",
        file="src/restoredrill/sources.py",
        old='return text.replace(password, "***")',
        new="return text",
        tier="1",
        expect="test_a_password_in_restics_output_is_hidden",
    ),
    Defect(
        name="backup written to: restic runs without --no-lock",
        file="src/restoredrill/sources.py",
        old='"--no-lock", "--no-cache", *arguments',
        new='"--no-cache", *arguments',
        # Den hurtige test fanger den allerede. Den rigtige restic fejler også på det
        # skrivebeskyttede repository i integrationstesten, men porten stopper før.
        tier="1",
        expect="test_every_command_is_read_only",
    ),
    Defect(
        name="hash check ignores a changed file",
        file="src/restoredrill/checks.py",
        old="if actual != expected:",
        new="if False:",
        tier="1",
        expect="test_hash_fails_when_one_byte_changed",
    ),
    Defect(
        name="sqlite check ignores the row minimum",
        file="src/restoredrill/checks.py",
        old="elif rows < minimum:",
        new="elif False:",
        tier="1",
        expect="test_sqlite_fails_when_a_table_has_too_few_rows",
    ),
    Defect(
        name="status calls a stale drill fresh",
        file="src/restoredrill/cli.py",
        old="if age > limit:",
        # Grænsen ganges op, så `limit` stadig bruges: ellers fanger ruff den ubrugte
        # variabel, og porten bliver rød af den forkerte grund.
        new="if age > limit * 1000:",
        tier="1",
        expect="test_status_is_1_when_a_drill_has_not_passed_within_its_limit",
    ),
    Defect(
        name="invalid image name for a random sandbox name",
        file="src/restoredrill/stack.py",
        old='self.project = sandbox.name.replace("_", "-")',
        new="self.project = sandbox.name",
        tier="1",
        expect="test_the_project_name_gives_valid_image_names",
    ),
    Defect(
        name="a corrupt history gives a traceback",
        file="src/restoredrill/cli.py",
        old="    except sqlite3.Error as error:",
        new="    except ZeroDivisionError as error:",
        tier="1",
        expect="test_every_user_error_gives_an_exit_code_and_a_message_but_no_traceback",
    ),
    Defect(
        name="a stack Compose calls ready but is not healthy passes",
        file="src/restoredrill/stack.py",
        old="not_ready = self._not_ready()",
        new="not_ready: list[str] = []",
        tier="1",
        expect="test_up_fails_when_compose_says_ready_but_a_container_is_not",
    ),
    Defect(
        name="rclone copies into the remote instead of from it",
        file="src/restoredrill/sources.py",
        old='["copy", self.remote, str(target)]',
        new='["copy", str(target), self.remote]',
        tier="1",
        expect="test_rclone.py::test_every_command_is_read_only",
    ),
    Defect(
        name="a sandbox inside an rclone remote is allowed",
        file="src/restoredrill/sources.py",
        old='if not str(answer["String"]).startswith("Local file system at "):',
        new="if True:",
        tier="1",
        expect="test_rclone_folder_is_the_local_folder_or_none",
    ),
    Defect(
        name="broken backup passes: the demo without its database",
        file="src/restoredrill/demo.py",
        old='(backup / "notes.sqlite").unlink()',
        new="pass",
        tier="all",
        expect="test_demo_with_the_database_removed_fails_and_names_it",
    ),
    Defect(
        name="endpoint missing from swagger.json",
        file="src/restoredrill/swagger.json",
        old='"/api/drills": {',
        new='"/api/removed-by-the-selftest": {',
        tier="1",
        expect="test_every_route_is_in_swagger_json_and_the_reverse",
    ),
    Defect(
        name="stack not torn down after the drill",
        file="src/restoredrill/runner.py",
        old="if stack is not None and stack.started:",
        new="if False:",
        tier="all",
        expect="test_nothing_is_left_after_a_failed_check",
    ),
]


def run_gate(folder: Path, tier: str, path: str | None = None) -> subprocess.CompletedProcess[str]:
    """Kør porten i `folder` og returnér exit-kode og output."""
    # "all" betyder tier 1 og 2. Tier 3 kloner repoet, og kopien her er ikke et git-repo.
    command = ["bash", "scripts/gate.sh", "--tier", "1" if tier == "1" else "2"]
    environment = dict(os.environ)
    # uv skal bruge kopiens eget miljø og ikke det, dette script selv kører i.
    environment.pop("VIRTUAL_ENV", None)
    if path is not None:
        environment["PATH"] = path
    return subprocess.run(
        command,
        cwd=folder,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,  # ét samlet output, så `expect` kan findes uanset kanal
        text=True,
        timeout=900,
    )


def stack_projects() -> set[str]:
    """Navnene på de Compose-projekter fra restoredrill, der har containere på maskinen lige nu."""
    listing = subprocess.run(
        [
            "docker",
            "ps",
            "--all",
            "--filter",
            "name=restoredrill-",
            "--format",
            '{{.Label "com.docker.compose.project"}}',
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {line for line in listing.stdout.splitlines() if line.startswith("restoredrill-")}


def remove_new_stacks(before: set[str]) -> None:
    """Fjern de stakke, der er kommet til siden `before`.

    Fejlen "stakken rives ikke ned" efterlader stakke med vilje. Bliver de stående, er den
    næste kørsel af porten rød, før den er begyndt. Kun nye projekter fjernes, så en øvelse,
    der kørte i forvejen, ikke bliver ramt.
    """
    for project in stack_projects() - before:
        subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                project,
                "down",
                "--volumes",
                "--remove-orphans",
                "--timeout",
                "0",
            ],
            capture_output=True,
            timeout=120,
        )


def inject(folder: Path, defect: Defect) -> str:
    """Læg fejlen ind i kopien og returnér filens oprindelige indhold, så den kan lægges tilbage."""
    file = folder / defect.file
    original = file.read_text()
    if defect.old == "":
        changed = original + defect.new
    else:
        # Findes teksten ikke præcis én gang, er koden ændret, og fejlen her skal skrives om.
        # Det må ikke ende som en fejl, der stille ikke blev lagt ind.
        if original.count(defect.old) != 1:
            sys.exit(f"selftest: '{defect.old}' is not found exactly once in {defect.file}")
        changed = original.replace(defect.old, defect.new)
    file.write_text(changed)
    return original


def check_missing_prerequisite(folder: Path, scratch: Path) -> bool:
    """Porten skal stoppe med en fejl, når restic mangler, i stedet for at springe et trin over."""
    # En PATH, hvor alt det nødvendige findes undtagen restic.
    bin_folder = scratch / "bin-without-restic"
    bin_folder.mkdir()
    for program in ["bash", "dirname", "uv", "docker"]:
        location = shutil.which(program)
        if location is None:
            sys.exit(f"selftest: {program} must be installed to run the self-test")
        (bin_folder / program).symlink_to(location)
    completed = run_gate(folder, "all", path=str(bin_folder))
    return completed.returncode != 0 and "missing prerequisite: restic" in completed.stdout


def main() -> int:
    """Kør alle beviserne. Returnerer 0, hvis porten afviste alt, den skulle afvise."""
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="restoredrill-selftest-") as scratch_name:
        scratch = Path(scratch_name)
        copy = scratch / "repo"
        shutil.copytree(ROOT, copy, ignore=SKIP)

        # Først uden fejl: er kopien allerede rød, beviser de røde kørsler bagefter ingenting.
        # Hele porten køres kun, hvis mindst én fejl har brug for den.
        widest_tier = "all" if any(defect.tier == "all" for defect in DEFECTS) else "1"
        baseline = run_gate(copy, widest_tier)
        if baseline.returncode != 0:
            print(baseline.stdout)
            print("selftest: the gate is red on the unchanged copy, so nothing can be proven")
            return 1
        print("ok    unchanged copy is green")

        if check_missing_prerequisite(copy, scratch):
            print("ok    gate stops when restic is missing")
        else:
            failures.append("missing prerequisite")
            print("FAIL  gate did not stop when restic was missing")

        for defect in DEFECTS:
            original = inject(copy, defect)
            stacks_before = stack_projects()
            completed = run_gate(copy, defect.tier)
            remove_new_stacks(stacks_before)
            (copy / defect.file).write_text(original)
            if completed.returncode != 0 and defect.expect in completed.stdout:
                print(f"ok    gate rejects: {defect.name}")
            else:
                failures.append(defect.name)
                print(f"FAIL  gate did not reject: {defect.name} (expected '{defect.expect}')")
                print(completed.stdout)

    if failures:
        print(f"selftest: {len(failures)} defect(s) got through the gate: {', '.join(failures)}")
        return 1
    print("selftest: the gate rejected every known defect")
    return 0


if __name__ == "__main__":
    sys.exit(main())
