# restoredrill

> En backup, du aldrig har gendannet, er ikke en backup.

`restoredrill` øver gendannelsen af en selvhostet tjeneste. Den henter den nyeste
backup ind i en lukket sandkasse, tjekker det gendannede data, starter tjenesten oven
på det i en isoleret Docker-stak og spørger den, måler hvor lang tid det tog, rydder
op efter sig og gemmer resultatet som bevis.

Eksamensprojekt i Python-valgfaget, efteråret 2026.

## Status

Projektet bygges i små skiver, og hver skive er én pull request. Det her virker nu:

| Del | Virker |
|---|---|
| Øvelse beskrevet i en TOML-fil | ja |
| Kilde: lokal mappe | ja |
| Check: bestemte filer findes | ja |
| Hele tjenesten startet i en isoleret Docker-stak | ja (Docker Engine på Linux) |
| Check: tjenesten svarer på HTTP; en kommando i containeren giver det forventede | ja |
| Oprydning efter bestået, fejlet, timeout, Ctrl+C, SIGTERM og lukket terminal | ja |
| Historik i SQLite | ja (gemmes; visning kommer) |
| Kilde: restic-repository (skrivebeskyttet, `--no-lock`) | ja |
| Kilde: rclone | på vej |
| Check: en fils SHA-256; en SQLite-database er hel og har rækker nok | ja |
| Indbygget demo, også med en ødelagt backup | ja (kræver Docker) |
| Rapport, alarm, API og dashboard | på vej |

## Prøv det

Kræver [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/BardieJoensen/restoredrill
cd restoredrill
uv run restoredrill demo                    # en hel øvelse på en lille note-app (kræver Docker)
uv run restoredrill demo --break database   # det samme med en backup, der mangler databasen
uv run restoredrill run examples/minimal/drill.toml   # kun filer
uv run restoredrill run examples/stack/drill.toml     # en hel tjeneste (kræver Docker)
```

Exit-koden er svaret til cron og scripts: `0` øvelsen bestod, `1` øvelsen fejlede,
`2` drill-filen, Compose-filen eller argumenterne er forkerte, `3` noget i omgivelserne
mangler (fx Docker, restic, en adgangskode i miljøet eller plads på disken), `130` øvelsen blev afbrudt (Ctrl+C, SIGTERM eller en lukket terminal).
Også efter en afbrydelse bliver stakken og sandkassen fjernet, før programmet slutter.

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

Demoen bygger en lille backup af en note-app (en side, en fil og en SQLite-database) i en
midlertidig mappe og kører alle slags checks på den. `--break database` fjerner databasen,
og `--break file` ændrer en fil, hvis SHA-256 bliver tjekket. Begge giver exit 1, og tabellen
siger hvorfor. Demoens kørsler gemmes i `demo-history.db` ved siden af den rigtige historik
(eller i `--db`), så de aldrig blandes med de rigtige drills.

## Checks af data

```toml
[[checks]]
name = "unchanged upload"
kind = "hash"
source = "data"
files = { "uploads/welcome.txt" = "fc2813db…" }   # det, `sha256sum` skriver

[[checks]]
name = "database"
kind = "sqlite"
source = "data"
path = "app.sqlite"
min_rows = { notes = 20, users = 1 }   # tabel = mindste antal rækker
```

`hash` beviser, at backup'en gav de samme bytes tilbage, ikke bare en fil med det rigtige
navn. Brug en fil, der aldrig ændrer sig i driften. `sqlite` tjekker en kopi af databasen
(med dens `-wal`-fil, hvis den har en), så det gendannede data ikke ændres. Den kører SQLites
eget `PRAGMA integrity_check`, kræver mindst én tabel og tæller rækkerne i de nævnte tabeller. Andre
databaser (PostgreSQL, MySQL) tjekkes med et `exec`-check inde i stakken, med databasens
eget værktøj.

## Kilde: et restic-repository

```toml
[[sources]]
name = "data"
kind = "restic"
repository = "/srv/backups/nextcloud"   # en mappe, eller fx sftp:user@host:/repo
password_env = "NEXTCLOUD_RESTIC_PASSWORD"   # navnet på miljøvariablen, aldrig selve koden
snapshot = "latest"   # standard; eller et snapshot-id. "latest" er den nyeste fra alle maskiner
path = "/var/www/nextcloud/data"   # mappen i snapshotten; standard er "/" (det hele)
```

```bash
export NEXTCLOUD_RESTIC_PASSWORD='...'
restoredrill run nextcloud.toml
```

Øvelsen læser kun: restic kører `snapshots` og `restore`, altid med `--no-lock`,
så den også virker på et repository, der er monteret skrivebeskyttet, og `--no-cache`, fordi
en rigtig gendannelse på en ny maskine heller ikke har en cache. Snapshotten slås op én gang,
og det er dens faste id, der gendannes. Adgangskoden går til restic gennem miljøet og står
aldrig i output eller historik, og en adresse med en adgangskode i (`rest:https://bruger:kode@…`)
bliver afvist: brug fx `RESTIC_REST_PASSWORD`. Gendannelsen måles først med `--dry-run`, og
er der ikke plads nok på disken, stopper øvelsen med exit 3, før noget gendannes. Forkert adgangskode, et repository, der ikke
findes, eller en mappe, der mangler i snapshotten, er en fejlet øvelse (exit 1): med det,
øvelsen fik, kunne backup'en ikke gendannes.

## En hel tjeneste: `[stack]`

Filer, der findes, beviser ikke, at tjenesten kan starte på dem. Med en `[stack]` starter
`restoredrill` din egen Compose-fil oven på det gendannede data, venter til tjenesten er
klar, og spørger den ([examples/stack](examples/stack)):

```toml
[stack]
compose_file = "compose.yml"   # relativt til drill-filens mappe
timeout_seconds = 60           # så længe må tjenesten være om at blive klar

[[checks]]
name = "front page"
kind = "http"                  # spørger containeren direkte på dens egen adresse
service = "web"
port = 80
path = "/"
contains = "Restored from backup"

[[checks]]
name = "page count"
kind = "exec"                  # kører en kommando i containeren, fx et SQL-kald
service = "web"
command = ["sh", "-c", "ls /www | wc -l"]
expect_stdout = "2"
```

I Compose-filen peger `${RESTOREDRILL_SANDBOX}` på mappen med det gendannede data, og hver
kilde ligger i en undermappe med kildens navn:

```yaml
services:
  web:
    image: busybox:1.37
    command: ["httpd", "-f", "-p", "80", "-h", "/www"]
    volumes:
      - ${RESTOREDRILL_SANDBOX}/site:/www:ro
    healthcheck:               # `up --wait` venter på dette, før der bliver spurgt
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1/"]
      interval: 1s
      retries: 30
networks:
  default:
    internal: true             # ingen vej ud af stakken
```

En øvelse må ikke kunne røre driften. Derfor bliver Compose-filen afvist (exit 2), før
noget startes, hvis den:

- åbner en port på maskinen (`ports`),
- bruger et netværk, der ikke er `internal: true`, eller som ikke er oprettet til øvelsen
  (`external` eller et fast `name`),
- bruger værtens netværk eller en anden `network_mode`, eller kører `privileged`,
- mounter en mappe uden for sandkassen, også gennem et link i backup'en, eller låner en
  anden containers volumes (`volumes_from: container:...`),
- bruger et volume, der findes i forvejen (`external` eller et fast `name`), eller som
  har en `driver` eller `driver_opts`.

Hver øvelse får sit eget projektnavn, så containere, netværk og volumes ikke kan forveksles
med andres. Bagefter bliver de fjernet, og Docker bliver spurgt, om de er væk. Det, en
container har skrevet som root i sandkassen, bliver også fjernet (med `chown` fra et af
stakkens egne images). Kan noget ikke fjernes, fejler øvelsen på oprydningstrinnet i stedet
for at lade det ligge i stilhed.

Reglerne fanger det, en Compose-fil kopieret fra driften typisk indeholder. De er ikke et
værn mod en fil, der er skrevet for at bryde ud: `devices`, `pid: host` og lignende bliver
ikke undersøgt, og et image, der bygges (`build`), har netværk, mens det bygges. Filer fra
`configs` og `secrets` er tilladt, fordi de er indstillinger, som tjenesten kun kan læse.

Staks-øvelser kræver Docker Engine på Linux. Docker Desktop (macOS, Windows) kan ikke nå en
containers adresse fra værten, så dér stopper øvelsen med exit 3 og en besked.

## Sådan er det bygget

| Fil | Opgave |
|---|---|
| `src/restoredrill/cli.py` | Kommandolinjen (argparse), tabellen (Rich) og exit-koderne |
| `src/restoredrill/config.py` | Læser og validerer drill-filen (tomllib og Pydantic) |
| `src/restoredrill/runner.py` | Kører øvelsen trin for trin og fjerner altid stakken og sandkassen |
| `src/restoredrill/sources.py` | Hvor backup'en hentes fra: en lokal mappe eller et restic-repository |
| `src/restoredrill/checks.py` | Spørgsmålene til det gendannede data (filer, hash, SQLite) og til den kørende tjeneste (HTTP, kommando) |
| `src/restoredrill/demo.py`, `demo_files/` | Den indbyggede demo: backup'en, drill-filen og Compose-filen |
| `src/restoredrill/stack.py` | Docker Compose: sikkerhedsreglerne, start, adresse, kommando og nedrivning |
| `src/restoredrill/proc.py` | Det ene sted, der kører andre programmer, altid med en tidsgrænse |
| `src/restoredrill/results.py` | Resultatet af et trin og af en hel kørsel (dataclasses) |
| `src/restoredrill/store.py` | Historikken (sqlite3) |

## Udvikling

```bash
uv sync                          # installér alt fra uv.lock
uv run pre-commit install        # kør de hurtige tjek før hvert commit
scripts/gate.sh                  # alle tjek: ruff, pyright, tests (kræver Docker og restic)
uv run python scripts/gate_selftest.py   # bevis, at tjekkene kan fejle
```
