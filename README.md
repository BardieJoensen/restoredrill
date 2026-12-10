# restoredrill

> En backup, du aldrig har gendannet, er ikke en backup.

`restoredrill` øver gendannelsen af en selvhostet tjeneste. Den henter den nyeste
backup ind i en lukket sandkasse, tjekker det gendannede data, måler hvor lang tid
det tog, rydder op efter sig og gemmer resultatet som bevis.

Eksamensprojekt i Python-valgfaget, efteråret 2026.

## Status

Projektet bygges i små skiver, og hver skive er én pull request. Det her virker nu:

| Del | Virker |
|---|---|
| Øvelse beskrevet i en TOML-fil | ja |
| Kilde: lokal mappe | ja |
| Check: bestemte filer findes | ja |
| Historik i SQLite | ja (gemmes; visning kommer) |
| Kilde: restic, checks af database og kørende tjeneste, rapport, API, dashboard | på vej, se [`docs/QUEUE.md`](docs/QUEUE.md) |

## Prøv det

Kræver [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/BardieJoensen/restoredrill
cd restoredrill
uv run restoredrill run examples/minimal/drill.toml
```

Exit-koden er svaret til cron og scripts: `0` øvelsen bestod, `1` øvelsen fejlede,
`2` drill-filen eller argumenterne er forkerte, `3` noget i omgivelserne mangler.

## En drill-fil

```toml
name = "minimal"

[[sources]]
name = "data"
kind = "local"
path = "backup"   # relativt til drill-filens mappe

[[checks]]
name = "important files"
kind = "files"
source = "data"
paths = ["notes.txt", "config/settings.ini"]
```

## Sådan er det bygget

| Fil | Opgave |
|---|---|
| `src/restoredrill/cli.py` | Kommandolinjen (argparse), tabellen (Rich) og exit-koderne |
| `src/restoredrill/config.py` | Læser og validerer drill-filen (tomllib og Pydantic) |
| `src/restoredrill/runner.py` | Kører øvelsen trin for trin og fjerner altid sandkassen |
| `src/restoredrill/sources.py` | Hvor backup'en hentes fra |
| `src/restoredrill/checks.py` | Spørgsmålene til det gendannede data |
| `src/restoredrill/results.py` | Resultatet af et trin og af en hel kørsel (dataclasses) |
| `src/restoredrill/store.py` | Historikken (sqlite3) |

Planen og begrundelserne står i [`docs/`](docs/): `BLUEPRINT.md` (hvad og hvorfor),
`QUEUE.md` (skiverne), `GATE.md` (hvordan vi ved, at det virker) og `DECISIONS.md`
(hvert valg og dets alternativ).

## Udvikling

```bash
uv sync                          # installér alt fra uv.lock
uv run pre-commit install        # kør de hurtige tjek før hvert commit
scripts/gate.sh                  # alle tjek: ruff, pyright, tests (kræver Docker og restic)
uv run python scripts/gate_selftest.py   # bevis, at tjekkene kan fejle
```

Projektet er bygget med hjælp fra en AI-agent. Arbejdsgangen står i [`AGENTS.md`](AGENTS.md).
