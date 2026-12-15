# Drill report: nextcloud

| | |
|---|---|
| Run | 1 |
| Started | 2026-12-15 03:00:00 UTC |
| Result | **FAIL** |
| Total time | 4.25 s |

## Time per phase

| Phase | Steps | Passed | Time |
|---|---:|---:|---:|
| fetch | 1 | 1 | 2.50 s |
| check | 1 | 0 | 0.75 s |
| cleanup | 1 | 1 | 1.00 s |

## Steps

| # | Phase | Step | Kind | Result | Time | Details |
|---:|---|---|---|---|---:|---|
| 1 | fetch | data | restic | pass | 2.50 s | restored 3 file(s) |
| 2 | check | files \| db | files | **fail** | 0.75 s | a.txt: missing |
| 3 | cleanup | sandbox | sandbox | pass | 1.00 s | sandbox removed |
