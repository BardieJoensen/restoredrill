# restoredrill

> En backup, du aldrig har gendannet, er ikke en backup.

`restoredrill` øver gendannelsen af en selvhostet tjeneste. Den henter den nyeste
backup ind i en lukket sandkasse, tjekker det gendannede data, starter tjenesten oven
på det i en isoleret Docker-stak og spørger den, måler hvor lang tid det tog, rydder
op efter sig og gemmer resultatet som bevis.

Eksamensprojekt i Python-valgfaget, efteråret 2026.

## Hvorfor

Mange tager backup, men få øver gendannelsen. Først når tjenesten kører igen på det
gendannede data, ved man, at backup'en duer: en database kan være kopieret midt i en
skrivning, en mappe kan mangle i backup-sættet, og ingen ved, hvor lang tid gendannelsen
tager, før den en dag er nødvendig. `restoredrill` gør øvelsen til én kommando, der kan køre
fra cron, og gemmer hver kørsel som bevis.

Hvad findes i forvejen? Backup-værktøjerne kan selv tjekke deres backup:
`restic check --read-data` læser alle data i repository'et og tjekker, at de er hele, og
duplicitys `verify` sammenligner backup'en med filerne på maskinen. Begge svarer på, om
backup'en kan læses, ikke på, om tjenesten kan komme op at køre igen.

To nyere værktøjer går et skridt videre, begge kun for restic:

- [restorable](https://github.com/restorable-dev/restorable) (Go) gendanner det nyeste
  snapshot fra ét restic-repository, tjekker filer og databaser, starter ét Docker-image på
  det gendannede data og måler, hvor lang tid gendannelsen tog.
- [restverify](https://github.com/niffyhunt/restverify) (Python) gendanner et snapshot,
  sammenligner det med de originale filer og gemmer en historik med et lille dashboard. Den
  starter ikke tjenesten.

`restoredrill` gør tre ting, som ingen af dem gør:

1. **Hele tjenesten, ikke ét image.** Tjenestens egen Compose-fil starter app, database og
   resten sammen i en isoleret stak oven på det gendannede data, og checks spørger den
   kørende tjeneste over HTTP og med kommandoer i containeren.
2. **Flere kilder i én øvelse, ikke kun restic.** En tjeneste kan have filerne i restic og
   database-dumpet som en rclone-kopi på en NAS eller i skyen. Én øvelse henter fra dem alle.
3. **Tiden for hele gendannelsen, fase for fase.** Hver fase bliver timet og gemt, så
   historikken, rapporten, API'et og dashboardet viser, hvor lang tid det tager at få hele
   tjenesten tilbage, og hvornår det sidst lykkedes.

## Hvad den kan

- **Henter backup'en** fra en lokal mappe, et restic-repository (kun læsning) eller alt, rclone
  kan læse: en NAS, en sky-tjeneste eller en anden maskine.
- **Tjekker det gendannede data:** at bestemte filer findes, en fils SHA-256, og at en
  SQLite-database er hel og har rækker nok.
- **Starter hele tjenesten** i en isoleret Docker-stak oven på det gendannede data og spørger
  den over HTTP eller med en kommando i containeren (Docker Engine på Linux).
- **Rydder altid op** efter bestået, fejlet, timeout, Ctrl+C, SIGTERM og lukket terminal.
- **Gemmer beviset:** historik i SQLite, en rapport i Markdown, `status` til cron og en
  valgfri alarm til ntfy.
- **Viser historikken** i et skrivebeskyttet API (Flask) og et dashboard (Streamlit), også i
  Docker.

Hvordan hver del sættes op, står i [REFERENCE.md](REFERENCE.md).

## Prøv det

Kræver Linux og [uv](https://docs.astral.sh/uv/). Windows virker ikke: programmet bruger signaler og
filrettigheder, som Windows ikke har.

```bash
git clone https://github.com/BardieJoensen/restoredrill
cd restoredrill
uv run restoredrill demo                    # en hel øvelse på en lille note-app (kræver Docker)
uv run restoredrill demo --break database   # det samme med en backup, der mangler databasen
uv run restoredrill run examples/minimal/drill.toml   # kun filer
uv run restoredrill run examples/stack/drill.toml     # en hel tjeneste (kræver Docker)
```

Demoen bygger en lille backup af en note-app (en side, en fil og en SQLite-database) i en
midlertidig mappe og kører alle slags checks på den. `--break database` fjerner databasen,
og `--break file` ændrer en fil, hvis SHA-256 bliver tjekket. Begge giver exit 1, og tabellen
siger hvorfor. Demoens kørsler gemmes i `demo-history.db` ved siden af den rigtige historik
(eller i `--db`), så de aldrig blandes med de rigtige drills.

Exit-koden er svaret til cron og scripts:

| Kode | Betydning |
|---|---|
| `0` | Øvelsen bestod |
| `1` | Øvelsen fejlede |
| `2` | Drill-filen, Compose-filen eller argumenterne er forkerte |
| `3` | Noget i omgivelserne mangler, fx Docker, restic, en adgangskode i miljøet eller plads på disken |
| `130` | Øvelsen blev afbrudt (Ctrl+C, SIGTERM eller en lukket terminal) |

Også efter en afbrydelse bliver stakken og sandkassen fjernet, før programmet slutter.

## Installér

Som et program på maskinen, fra en udgivelse på GitHub:

```bash
uv tool install git+https://github.com/BardieJoensen/restoredrill@v1.0.3
restoredrill --version
```

Eller prøv den uden at installere noget, fra TestPyPI. Afhængighederne (httpx, pydantic, rich)
kommer fra det rigtige PyPI, fordi TestPyPI ikke har dem eller kun har meget gamle versioner:

```bash
uvx --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ restoredrill --version
```

Selve øvelserne kører på maskinen, fordi de bruger dens Docker og restic. API'et og
dashboardet kan køre i Docker (se [REFERENCE.md](REFERENCE.md#api-og-dashboard-i-docker)).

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

Andre kilder (restic, rclone), flere checks og en hel tjeneste med `[stack]` står i
[REFERENCE.md](REFERENCE.md). [examples/](examples) har en drill-fil, der kun tjekker filer,
og en, der starter en hel tjeneste.

## Historik, rapport og status

Hver øvelse gemmes i en SQLite-fil (`--db`, ellers `$RESTOREDRILL_DB`, ellers
`~/.local/share/restoredrill/history.db`).

```bash
restoredrill validate nextcloud.toml        # tjek en drill-fil uden at køre noget
restoredrill history                        # de seneste kørsler
restoredrill report 12 --output run-12.md   # bevis-rapporten for kørsel 12
restoredrill status --max-age-days 7        # exit 1, hvis en drill fejlede sidst eller er for gammel
```

Rapporten viser, hvornår øvelsen kørte, tiden for hver fase (hent, check, oprydning) og
hvert trin. Der er ingen indbygget planlægning; cron eller en systemd-timer kører øvelsen,
og `status` er alarmen for "ingen har kørt den":

```cron
0 3 * * 0   restoredrill run /etc/restoredrill/nextcloud.toml
0 8 * * *   restoredrill status --max-age-days 8 || echo "a restore drill is stale" | mail -s restoredrill root
```

Exit-koden (`1`, når øvelsen fejler) virker med alt, der allerede overvåger cron-jobs, fx en
mail fra cron, systemd's `OnFailure=` eller [Healthchecks.io](https://healthchecks.io). Vil du
have en alarm til telefonen, kan øvelsen selv sende en til ntfy
([REFERENCE.md](REFERENCE.md#alarm-til-ntfy)).

## Sådan er det bygget

| Fil | Opgave |
|---|---|
| `src/restoredrill/cli.py` | Kommandolinjen (argparse), tabellen (Rich) og exit-koderne |
| `src/restoredrill/config.py` | Læser og validerer drill-filen (tomllib og Pydantic) |
| `src/restoredrill/runner.py` | Kører øvelsen trin for trin og fjerner altid stakken og sandkassen |
| `src/restoredrill/sources.py` | Hvor backup'en hentes fra: en lokal mappe, et restic-repository eller en rclone-remote |
| `src/restoredrill/checks.py` | Spørgsmålene til det gendannede data (filer, hash, SQLite) og til den kørende tjeneste (HTTP, kommando) |
| `src/restoredrill/demo.py`, `demo_files/` | Den indbyggede demo: backup'en, drill-filen og Compose-filen |
| `src/restoredrill/stack.py` | Docker Compose: sikkerhedsreglerne, start, adresse, kommando og nedrivning |
| `src/restoredrill/proc.py` | Det ene sted, der kører andre programmer, altid med en tidsgrænse |
| `src/restoredrill/results.py` | Resultatet af et trin og af en hel kørsel (dataclasses) |
| `src/restoredrill/store.py` | Historikken (sqlite3): gemme og læse kørsler |
| `src/restoredrill/report.py` | Bevis-rapporten for én kørsel i Markdown |
| `src/restoredrill/notify.py` | Alarmen til ntfy (httpx) |
| `src/restoredrill/api.py`, `swagger.json` | Det skrivebeskyttede API (Flask) og dets beskrivelse |
| `src/restoredrill/dashboard/` | Dashboardet: `client.py` taler med API'et (httpx), `app.py` og `pages/` er siderne |
| `Dockerfile`, `compose.yml`, `.env.example` | Imaget med API'et og dashboardet, og hvordan de startes |

## Udvikling

```bash
uv sync                          # installér alt fra uv.lock
uv run pre-commit install        # kør de hurtige tjek før hvert commit
scripts/gate.sh --tier 1         # de hurtige tjek: ruff, pyright, unit-tests
scripts/gate.sh                  # alle tjek, også integrationstests, en ren klon, wheel'et og
                                 # Docker-imaget (kræver Docker, restic, git og curl)
```

## Licens

MIT, se [LICENSE](LICENSE).
