# Decisions

Append-only. `user` means the user decided. `auto` means the agent decided under the autonomy rules; review these when convenient. To overturn one, add a new entry that supersedes it.

## D001 — 2026-12-07 — Build a recovery rehearsal tool for whole services [user]
Chose this over eight other ideas because it is a real gap on the user's own server and existing tools (`restorable`, `restverify`) stop at one restic repository and keep no history. The claim is "better on three named points", not "nothing like it exists".

## D002 — 2026-12-10 — The project and command are called `restoredrill` [user]
Chose it over `backdrill`, `restoreproof` and `generalprove` because it says what the tool does. `drill` alone is a DNS tool on Linux. The name was free on PyPI.

## D003 — 2026-12-10 — Scope for hand-in: core plus a read-only API [user]
Local and restic sources; files, SQLite, HTTP and exec checks; history, report, ntfy; CLI; Flask API; Streamlit dashboard; image; demo. rclone and TestPyPI only if the deadline is the 18th. Chose this over dropping Flask, because the API shows session 5 and gives the dashboard a real "API is down" case.

## D004 — 2026-12-10 — Public GitHub repository; the agent pushes, opens and merges pull requests [user]
One branch and one pull request per slice in `BardieJoensen/restoredrill`. The agent merges when the gate and the review are green; the user reads each pull request afterwards. Chosen so the build never waits. This authorises pushing branches, opening and merging pull requests and creating releases in that repository only.

## D005 — 2026-12-10 — The build files stay in the repository [user]
`docs/`, `AGENTS.md` and `scripts/gate*.sh` are visible. AI is allowed and the course asks for openness about it; the decision log and the gate are exam material. They must stay short.

## D006 — 2026-12-10 — Aim for 16 Dec 12:00 [auto]
The course repository says the 16th and WISEflow says the 18th. The earlier date is safe either way. Revisit when clbo answers.

## D007 — 2026-12-10 — Danish prose, English code [auto]
README, comments, docstrings and commit messages are in Danish, as in the user's earlier `fredagsbar` project and because the exam is in Danish. Identifiers, program output and `docs/` are in English, like restic's and Docker's own output. Revisit if the user wants one language throughout.

## D008 — 2026-12-10 — Python 3.12, uv, src layout, ruff, pyright [auto]
All taught in sessions 2 and 8. The src layout is what `uv init --package` creates and keeps tests from importing the folder instead of the installed package.

## D009 — 2026-12-10 — argparse and Rich for the CLI [auto]
Chose argparse over typer and click: it is the one demonstrated in session 4, is in the standard library, and nothing happens that is not written out, which makes every line explainable. Rich draws the result table.

## D010 — 2026-12-10 — Drill file in TOML, validated by Pydantic [auto]
Chose TOML over YAML: `tomllib` is built in and the course already uses TOML. Pydantic gives clear errors for bad input from outside; dataclasses hold results made inside the program.

## D011 — 2026-12-10 — restic and Docker are run as programs through one subprocess wrapper [auto]
Chose their CLIs over the Docker SDK and restic bindings: one mechanism to explain, the same commands a person would type, and no extra dependencies. One wrapper sets the timeout and captures output everywhere.

## D012 — 2026-12-10 — History in SQLite with the standard library [auto]
Chose `sqlite3` over JSON files and over an ORM: queries by drill and date are one line of SQL the user already knows, and there is no server to run.

## D013 — 2026-12-10 — Stacks run on an internal network and are probed over the container address; Linux only [auto]
Chose this over publishing a port on localhost, which needs a network that can also call out. Measured on Docker 29.1.3: the host got 200 from the container, and the container could reach neither the internet nor the host's LAN address. Docker Desktop cannot route to container addresses, so stack checks exit 3 there. Revisit if the examiner must run it on macOS or Windows.

## D014 — 2026-12-10 — One `exec` check instead of Postgres and MySQL checks [auto]
A command run inside a stack service, with its output compared to an expected value, covers row counts in any database with a few lines of code. The stack's own database image loads the dump.

## D015 — 2026-12-10 — The CLI is a wheel on the host; the image holds the API and dashboard [auto]
A drill needs the host's Docker and restic and real host paths for mounts. Running it in a container would mean handing over the Docker socket and translating paths. The API and dashboard only read the history file, so they fit an image.

## D016 — 2026-12-10 — No built-in scheduler [auto]
cron or a systemd timer runs drills. `restoredrill status --max-age-days` exits 1 when a drill has not passed recently, which is the alert for "nobody ran it".

## D017 — 2026-12-10 — The API is read-only, needs `X-API-Key`, runs under gunicorn in the image [auto]
Read-only because drills are started on the host, not over HTTP. The key and `.env` handling follow sessions 6 and 8. Flask's own server is for development, so the image uses gunicorn. `swagger.json` is written by hand and a test compares it with the routes.

## D018 — 2026-12-10 — Flask, gunicorn and Streamlit are an optional extra [auto]
`restoredrill[web]`. A server that only runs drills should not install Streamlit's dependency tree. Revisit in S06 if it complicates the code.

## D019 — 2026-12-10 — pytest, with integration tests against real restic and Docker [auto]
Faking the two tools would test the fakes. The safety claims (nothing left behind, backup untouched) can only be shown against the real programs.

## D020 — 2026-12-10 — Each slice ends with a study note outside the repository [auto]
In `~/Nextcloud/School/KEA/4.semester/Python/study/`, in English like the fredagsbar guide: what each new file does, why it is built this way, the alternative, the course session it connects to, and five exam questions with answers. The repository holds the product; the notes are the user's preparation.

## D021 — 2026-12-10 — The repository lives in `~/fall2026/restoredrill` [auto]
Next to the earlier course work, not in Nextcloud, which would sync `.venv` and `.git`.

## D022 — 2026-12-10 — The pre-commit framework runs the fast gate [auto]
Chose `pre-commit` with one local hook over a hand-made `.git/hooks` file: session 2 introduced it, and its configuration is a tracked file, so a clone gets the same hook with `uv run pre-commit install`.

## D023 — 2026-12-10 — The gate self-test is a Python script [auto]
`scripts/gate_selftest.py` instead of the `gate-selftest.sh` named in the first plan. Replacing text in a file and comparing output is clearer in Python than in bash, and it is the language the student is examined in. Each defect also names a text that must appear in the gate's output, so a red gate for the wrong reason does not count.

## D024 — 2026-12-10 — Relative paths in a drill file count from the file's own folder [auto]
Not from the folder the command is run in. The same drill file then works from cron, from another folder and in tests. Docker Compose does the same.

## D025 — 2026-12-10 — A failed fetch stops the drill; a failed check does not [auto]
Checks on data that never arrived would only add noise, and the failed fetch step already fails the run. After a failed check the rest still run, so one drill shows everything that is wrong.

## D026 — 2026-12-10 — pyright in strict mode, `uv_build` as build backend [auto]
Strict forces a type on every function, which is the point of session 3a and costs nothing in a new code base. `uv_build` is what `uv init --package` (session 8) sets up; hatchling from session 2 would work equally well.

## D027 — 2026-12-10 — Check paths must be relative and stay inside their source [auto]
An absolute path or `..` in a files check would let it pass on a file that never came from the backup. That is false evidence, so the drill file is refused with exit 2.

## D028 — 2026-12-10 — Cleanup is a recorded step, and a sandbox that stays behind fails the drill [auto]
Both S01 reviews found that a read-only folder in a backup left the sandbox on disk while the drill reported a pass. Folders are now made writable before removal, and every run ends with a `cleanup` step that fails if the sandbox still exists. Left-behind restored data is a safety failure, so it must show in the history. Later slices add stack teardown to the same phase.

## D029 — 2026-12-10 — A file only counts if its real location is inside the restored data [auto]
Review finding: a symlink in a backup pointing at `/etc/hostname` let the files check pass. The check now resolves links and refuses a result outside the source's folder. Links that stay inside (`current -> v2`) still work. This completes D027.

## D030 — 2026-12-10 — The work folder is checked before the sandbox is created [auto]
Review finding: `--workdir` inside a backup created a folder in the backup before the source refused it. The check moved from `LocalSource` to the runner, runs before `mkdtemp`, and is exit 2 (wrong argument). A work folder that cannot be written is exit 3.

## D031 — 2026-12-10 — The history file carries a format number [auto]
Review finding: `CREATE TABLE IF NOT EXISTS` does nothing on an old file, so a later change of columns would break every run on an existing history. `PRAGMA user_version` is set to 1; a file with another number is refused with a message and exit 3. The number changes only when a released version's tables change.

## D032 — 2026-12-10 — Skip markers are forbidden in tests [auto]
Review finding: a test marked skip leaves the gate green without running. The gate now stops if `tests/` contains a skip or xfail marker. A test that needs Docker or restic must fail when they are missing, as the gate itself does.

## D033 — 2026-12-10 — `results.py` added to the blueprint's module table [auto]
The dataclasses for results got their own module so `store.py`, `cli.py` and `runner.py` can import them without importing each other. This is a detail inside the approved architecture, noted here because the blueprint text changed.

## D034 — 2026-12-10 — Review findings deferred, not rejected [auto]
Ctrl+C still prints a traceback (the sandbox is removed): signal handling is designed in S02 with stack teardown, and S02 now has a criterion for it. The self-test does not prove the `uv lock --check` stage or the Docker prerequisite: the first needs the network to fail for the right reason, the second is the same code path as restic. Both are listed under blind spots in GATE.md.
