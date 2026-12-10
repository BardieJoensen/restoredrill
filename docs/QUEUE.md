# Queue

Vertical slices, riskiest first. Each criterion names the check that proves it. `[xreview]` means the slice also gets a second, independent Opus review.

Every slice ships as one branch and one pull request (D004), and ends with a study note (D020). Feature freeze is Mon 14 Dec; hand-in is Wed 16 Dec 12:00 (D006).

## Now

- [ ] S02 — see the first entry under Next

## Next

- [ ] S02 — user can rehearse a whole service in isolation: a `[stack]` compose file, `http` and `exec` checks [xreview]
  - unit tests: the validator refuses a published port, a non-internal network, a host mount outside the sandbox, host networking and privileged mode
  - integration test: a stack serving restored data passes the `http` check over the container address and the `exec` check on stdout
  - leak test: no container, network or volume of the project remains after a pass, a failed check, an `up --wait` timeout and Ctrl+C
  - Ctrl+C and SIGTERM end with a message and exit 130, without a traceback, after teardown (deferred from the S01 review, D034)
  - files a container wrote into the sandbox as root are still removed, or the cleanup step fails visibly (D028)
  - a Docker Desktop engine gives exit 3 with a message (unit test with a faked `docker info`)
- [ ] S03 — user can drill a restic backup [xreview]
  - integration test: a repository made in the test is restored with `--no-lock` and passes a files check
  - the repository's file hashes are identical before and after the drill
  - a missing or wrong password variable gives exit 2 or 3 with a message; the secret appears in no output and no history row
  - too little disk space (patched) is refused before restic runs
- [ ] S04 — user sees a broken backup fail with a clear reason: hash and SQLite checks, `restoredrill demo`
  - unit tests: a corrupt SQLite file fails the integrity check; a table below its minimum row count fails; a changed file fails its hash
  - `restoredrill demo` exits 0; `restoredrill demo --break database` exits 1 and names the missing database
  - the demo passes with restic removed from `PATH`
- [ ] S05 — user has evidence and is alerted: `history`, `report`, `status`, ntfy
  - `report` matches a stored example, shows the time of every phase and contains no secret
  - `status` exits 1 with a message on an empty history and on a drill older than its limit, 0 when fresh
  - with ntfy down or slow, the run is still stored, a warning is printed and the exit code is unchanged (fake transport)
- [ ] S06 — user can read drill history over HTTP: read-only Flask API
  - Flask test client: 200 on every endpoint, JSON 404 for an unknown run, 401 without the key, empty list on an empty history
  - every route in the app is in `swagger.json` and the reverse
  - the API refuses to start without its key, with a message
- [ ] S07 — user sees every service at a glance: Streamlit dashboard
  - API client tests with a fake transport: API down, timeout, 401 and 500 each give a typed error
  - Streamlit `AppTest`: the overview renders with data, with an empty history and with the API down, without an exception
  - the detail page shows the steps of the run chosen on the overview (filter kept in `st.session_state`)
- [ ] S08 — a new user can install and run it from the README: wheel, image, compose, release v1.0.0
  - tier 3: a clean clone runs the README's commands and the demo passes
  - the wheel installs into a fresh environment and `restoredrill --version` prints 1.0.0
  - `docker compose up --wait` gives 200 from the API's health endpoint and from the dashboard
  - `.env` is ignored by git and `.env.example` holds no values
- [ ] S09 — nothing the user does produces a traceback: hardening sweep
  - one parametrised test: malformed TOML, unknown key, missing file, Docker not running, restic missing, invalid compose file, unwritable sandbox, corrupt history database → the expected exit code and message, and no `Traceback` in the output
  - no unused code: `ruff` with the unused-code rules is clean and every module is imported by something
  - the hand-in checklist in the README is ticked, including "someone else has tried it"

## Only if the deadline is 18 Dec

- [ ] S10 — user can drill an rclone copy (third source kind)
- [ ] S11 — user can install it with `uvx` from TestPyPI

## Done
- [x] S01 — walking skeleton (2026-12-10, 83eae9f, D022–D034): `restoredrill run` copies a local source into a sandbox, runs a files check, stores the run and prints a table [xreview]
  - `scripts/gate.sh` runs every tier and exits non-zero on a missing prerequisite → `scripts/gate_selftest.py`, line "gate stops when restic is missing"
  - the gate rejects the lint, type and always-pass defects in GATE.md → `uv run python scripts/gate_selftest.py` exits 0 and prints one "gate rejects" line per defect
  - the CLI on a fixture exits 0 and adds a run with two passed steps to the history → `tests/test_cli.py::test_run_passes_and_is_stored`
  - with a required file missing it exits 1 and the stored step names the file → `tests/test_cli.py::test_run_fails_when_a_required_file_is_missing`
  - the sandbox is made in the work folder, is gone after every run (also with read-only folders and after a crash) and the backup is untouched → `test_run_leaves_no_sandbox_and_does_not_touch_the_backup`, `tests/test_runner.py` (4 tests), `test_workdir_inside_the_backup_is_refused_before_anything_is_created`
  - a link out of the restored data is not evidence → `tests/test_checks.py::test_a_link_out_of_the_restored_data_does_not_count`
  - a bad drill file gives exit 2, a message, no traceback and no history row → `tests/test_cli.py::test_bad_drill_file_gives_exit_2_and_a_message` (8 cases), `test_drill_file_that_is_not_text_gives_exit_2`
  - the installed `restoredrill` command works → `tests/test_entrypoint.py` (tier 2)
  - the gate runs on pre-commit (`.pre-commit-config.yaml`) and in CI (`.github/workflows/ci.yml`) → a green CI run on the pull request in the public repository
