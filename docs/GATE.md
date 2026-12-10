# Gate

**Gate command:** `scripts/gate.sh`

One entry point runs every tier this machine can run. A missing prerequisite (uv, Docker, restic) exits non-zero and never skips a stage, because a skipped stage in a green run looks exactly like a pass. `scripts/gate.sh --tier 1` is what the pre-commit hook runs.

## Tiers

| Tier | Where / when | Catches | Blind to | Runtime |
|---|---|---|---|---|
| 1 | every commit (pre-commit hook), CI | no skip markers in tests, `uv lock --check`, `ruff check`, `ruff format --check`, pyright, pytest unit tests: drill-file validation, checks on temp folders, compose safety validation, store, report, API with Flask's test client, `swagger.json` drift, API client and ntfy against a fake transport, CLI exit codes, no traceback on bad input | Real restic, real Docker, the built wheel and image | ~15 s |
| 2 | `scripts/gate.sh`, CI | pytest integration tests: the installed command runs a drill; restic restore from a repository made in the test, repository unchanged afterwards, compose stack up, probe, `exec`, teardown; leak test after pass, fail, timeout and Ctrl+C; the demo passes, and fails when the backup is broken | Other Docker versions, Docker Desktop, large backups, real services | ~2 min |
| 3 | `scripts/gate.sh` from S08, before hand-in | Clean clone into a temp folder: the README's commands run, the wheel builds and installs into a fresh environment, `docker compose up --wait` gives a healthy API and dashboard | Another person's machine; whether the README is understandable | ~3 min |

## Known-bad inputs (the gate must reject these)

| Defect | Injected how | Must fail at |
|---|---|---|
| Unused import; unformatted code | append a bad line to a module (two defects) | tier 1 |
| Type error | function returns `str` where `int` is declared | tier 1 |
| A check that always passes | `FilesCheck` reports pass for a missing file | tier 1 |
| A skipped test | a `skip` marker on an existing test | tier 1 |
| False evidence through a link | `FilesCheck` accepts a link that points outside the restored data (found in the S01 review) | tier 1 |
| Sandbox left behind | read-only folders are not made writable before removal (found in the S01 review) | tier 1 |
| Safety validation off | validator accepts a compose file that publishes a port | tier 1 (from S02) |
| A secret in the output | restic password printed in an error message | tier 1 (from S03) |
| Endpoint missing from `swagger.json` | delete one path from the file | tier 1 (from S06) |
| Stack not torn down | skip `down` in the runner | tier 2 (from S02) |
| Backup written to | drop `--no-lock`, or write a file into the source | tier 2 (from S03) |
| Broken backup passes | drill on the demo backup without its database exits 0 | tier 2 (from S04) |

`scripts/gate_selftest.py` injects each defect into a scratch copy and requires the gate to fail with the expected message, after first requiring the unchanged copy to be green. It also proves that the gate stops when restic is missing. Rows marked "from Sxx" are added to the script in that slice. When a real defect gets past the gate, add it here as a new row.

## Known blind spots

- The `uv lock --check` stage and the Docker prerequisite are not in the self-test (D034). Removing either line from `gate.sh` would go unnoticed; reading the script's diff in review catches it.
- Docker Desktop and other operating systems: no tier runs there. A second machine would catch it.
- The dashboard's look and wording: tests only prove it renders with data, with none and with the API down. The user checks it by eye.
- README commands are copied into the tier 3 script by hand, so the two can drift. Reading both at each release catches it.
- Whether a new user gets stuck: only the "someone else tries it" test before hand-in catches that.
- Backups larger than the test fixtures: timeouts and the disk-space check are tested with small data and patched numbers.
