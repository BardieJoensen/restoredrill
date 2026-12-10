# restoredrill: Blueprint

Status: approved 2026-12-10
<!-- Approved by the user in the planning session of 2026-12-10 (name, scope, GitHub flow, build files: D002–D005). A change of scope or architecture is an escalation, not an edit. -->

## What and for whom

`restoredrill` rehearses the recovery of a self-hosted service. It fetches the latest backup into a private sandbox, checks the restored data, starts the service from it in an isolated Docker stack, probes it, times every phase, tears everything down and stores the result. It is for people who run their own services with data that matters on Linux and Docker: self-hosters, small software companies, IT firms with several customers.

"Working" from outside: `restoredrill run nextcloud.toml` exits 0 when the service came back and 1 when it did not, with a report that names the failing step. A dashboard shows every service, when it last passed a drill and how long recovery took.

It is also the exam project for the Python elective (hand-in 16 Dec 2026 12:00, oral exam 19–21 Jan 2027). The student must be able to explain every line, so small and plain beats clever.

What exists (checked 2026-12-07): `restorable` (Go) restores one restic repository and boots one container; `restverify` (Python) diffs restored files against the source. Neither rehearses a whole service from several sources, and neither keeps history or evidence. Those are the three points this project is better on.

## Non-goals

- Making backups, or restoring into production. It only rehearses.
- A built-in scheduler. cron or a systemd timer runs `restoredrill run`; `restoredrill status` reports stale drills (D016).
- Backup tools other than local folders and restic before hand-in. rclone comes only if the deadline is the 18th.
- Dedicated Postgres or MySQL checks. The `exec` check covers them (D014).
- Docker Desktop (macOS, Windows) for stack checks (D013).
- PDF reports, user accounts, a write API.

## Constraints

- Python 3.12, and tools taught in the course: `uv`, `pyproject.toml`, ruff, pyright, argparse, Rich, Pydantic, dataclasses, Flask, httpx, `.env`, Streamlit, Docker, Compose, SemVer.
- New to learn, each small enough to explain: `subprocess`, `sqlite3`, `tomllib`, `tempfile`, `shutil`, `hashlib`, `signal`, pytest.
- Every line gets explained at the exam: no metaprogramming, no dead code, short functions, a docstring on each that says what and why. Target at most about 1,500 lines of application code.
- Production, not a prototype: bad input, a missing tool, a dead API or an empty database gives a clear message and an exit code, never a traceback.
- Runs from a clean clone with `uv` and Docker. The demo needs no restic and no private data.
- Development machine: Linux laptop with Docker Engine 29, restic 0.18, uv 0.12.

## Architecture

```
drill.toml ─► config ─► runner ─┬─► sources  (local | restic)  ─► sandbox dir
                                ├─► checks   (files | sqlite)      on the sandbox
                                ├─► stack    (docker compose up, internal network)
                                ├─► checks   (http | exec)         on the stack
                                └─► store (SQLite) ─► cli table · report · ntfy
                                                 └──► api (Flask) ─► dashboard (Streamlit, httpx)
```

Package `restoredrill` (src layout):

| Module | Job |
|---|---|
| `cli.py` | argparse commands `validate`, `run`, `history`, `report`, `status`, `demo`; Rich output; exit codes |
| `config.py` | Pydantic models for the drill file, read with `tomllib`; secrets resolved from the environment |
| `runner.py` | Runs one drill in order, times each step, guarantees teardown |
| `sources.py` | `Source` base class; `LocalSource`, `ResticSource` |
| `checks.py` | `Check` base class; `FilesCheck`, `SqliteCheck`, `HttpCheck`, `ExecCheck` |
| `stack.py` | Compose wrapper: safety validation, `up --wait`, container address, `exec`, `down -v` |
| `proc.py` | The one `subprocess` wrapper: timeout, exit code, captured output, typed error |
| `results.py` | Dataclasses for the result of a step and of a run |
| `store.py` | `sqlite3` history: runs and their steps |
| `report.py` | Dated Markdown evidence report for one run |
| `notify.py` | ntfy message through httpx |
| `api.py` | Read-only Flask API over the store, `swagger.json` |
| `dashboard/` | Streamlit pages and the httpx API client |
| `demo/` | Synthetic data, a drill file and a compose file for the bundled demo |

Exit codes: 0 drill passed; 1 drill failed or is stale; 2 bad drill file or usage; 3 the environment is missing something (Docker, restic, disk space, platform, a history file that cannot be written).

Every run is a list of steps in three phases: `fetch`, `check`, `cleanup`. Cleanup is recorded like any other step (D028).

Delivery (D015): the CLI is installed on the host as a wheel, because it needs the host's Docker and restic. The Docker image ships the API and the dashboard, which only read the history database.

## Safety rules

These are the production design, and each has a test.

1. **Read-only against backups.** Local sources are copied, never moved. restic runs only `snapshots`, `stats` and `restore`, always with `--no-lock`.
2. **Private sandbox.** Created with `tempfile`, never inside a source, removed in `finally`. A sandbox that could not be removed fails the drill.
3. **Isolated stack.** Project name `restoredrill-<run id>`. Before `up`, the resolved compose file is refused if it publishes a port, uses a network that is not `internal`, mounts a host path outside the sandbox, uses host networking or runs privileged. The host probes the container address directly; the restored app cannot call out or send mail.
4. **Teardown on every exit path**: pass, fail, timeout, Ctrl+C, SIGTERM.
5. **Disk space checked** before anything is restored.
6. **Secrets only from the environment.** The drill file names the variable. Values never reach output, history or reports.
7. **A timeout on every subprocess and HTTP call.**
8. **A check that could not run is not a pass**, and neither is a file reached through a link that leaves the restored data.

## Stack

| Concern | Choice | Decision |
|---|---|---|
| Language, packaging, lint, types | Python 3.12, uv, src layout, ruff, pyright | D008 |
| CLI | argparse, Rich | D009 |
| Drill file | TOML via `tomllib`, validated by Pydantic; dataclasses for results | D010 |
| restic and Docker | their own CLIs through one `subprocess` wrapper | D011 |
| History | `sqlite3` from the standard library | D012 |
| Stack isolation and probe | internal network, probe over the container address, Linux Docker Engine only | D013 |
| Database checks | generic `exec` check | D014 |
| Delivery | wheel for the CLI, image for API and dashboard | D015 |
| Scheduling | none built in | D016 |
| API | Flask, read-only, `X-API-Key`, gunicorn in the image, `swagger.json` with a drift test | D017 |
| Dashboard | Streamlit reading the API through httpx; web parts are an optional extra | D018 |
| Tests | pytest; integration tests use real restic and real Docker | D019 |

## Risks and unknowns

- **Teardown and isolation are the hard part** and the core of the safety claim. S02 builds and tests them first, with a leak test after every exit path.
- **Host-to-container probing on an internal network** was measured on this laptop on 2026-12-10 (Docker 29.1.3): probe got 200, the container could not reach the internet or the host's LAN address. It does not work on Docker Desktop; S02 detects that and exits 3 with a message. If the examiner needs macOS, D013 must be revisited.
- **Six days, three courses.** Slices S01–S09 are ordered so that stopping after any of them leaves something that works. Cut order if behind: the Flask API (dashboard reads the store), ntfy, the trend chart.
- **Criterion 1 ("new or better").** The pitch to clbo on 10 Dec may change the emphasis, not the core.
- **Understanding.** Code that passes the gate but cannot be explained fails the exam. Each slice ends with a study note (D020), and the user reads each pull request.
