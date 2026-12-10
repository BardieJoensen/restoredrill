# restoredrill

Rehearses the recovery of a self-hosted service from its backups, and keeps the evidence. Exam project for the Python elective, autumn 2026.

This project is built with buildloop. Start from the docs, not the code:
- `docs/BLUEPRINT.md`: what we're building, constraints, architecture. It is approved, so changes to it are escalations.
- `docs/QUEUE.md`: the slices. The first unchecked one is next.
- `docs/GATE.md`: `scripts/gate.sh` must be green before every commit.
- `docs/DECISIONS.md`: why things are the way they are. Append to it; don't rewrite it.

## Commands
- gate: `scripts/gate.sh` (fast tier only: `scripts/gate.sh --tier 1`)
- run from source: `uv run restoredrill --help`
- tests: `uv run pytest` (unit), `uv run pytest -m integration` (needs Docker and restic)

## Conventions
- **The student must explain every line at an oral exam.** Write plain Python at the level of the course: no metaprogramming, no clever one-liners, no code that is not used. Short functions. Prefer the standard library and the libraries in the blueprint; a new dependency needs a decision entry.
- Every module, class and function has a Danish docstring that says what it does and why. Comments are Danish. Identifiers and program output are English (D007).
- Every failure the user can cause ends in a message and an exit code (0, 1, 2, 3; see the blueprint), never a traceback.
- Every subprocess goes through `proc.py`. Every subprocess and HTTP call has a timeout.
- Commits: `type(scope): hvad` in Danish, small and frequent, no AI attribution of any kind.
- One branch `sNN-<slug>` and one pull request per slice. Merge with a merge commit when CI and the review are green, then delete the branch (D004). The pull request text gives the order to read the files in.
- A slice is not done until its study note is written (D020). The notes live outside this repository.
