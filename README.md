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

## Status

Det her virker:

| Del | Virker |
|---|---|
| Øvelse beskrevet i en TOML-fil | ja |
| Kilde: lokal mappe | ja |
| Check: bestemte filer findes | ja |
| Hele tjenesten startet i en isoleret Docker-stak | ja (Docker Engine på Linux) |
| Check: tjenesten svarer på HTTP; en kommando i containeren giver det forventede | ja |
| Oprydning efter bestået, fejlet, timeout, Ctrl+C, SIGTERM og lukket terminal | ja |
| Historik i SQLite, `history`, bevis-rapport i Markdown, `status` til cron | ja |
| Alarm til ntfy, når en øvelse fejler | ja |
| Kilde: restic-repository (skrivebeskyttet, `--no-lock`) | ja |
| Kilde: alt, rclone kan læse (NAS, sky, en anden maskine) | ja |
| Check: en fils SHA-256; en SQLite-database er hel og har rækker nok | ja |
| Indbygget demo, også med en ødelagt backup | ja (kræver Docker) |
| Skrivebeskyttet API (Flask) med nøgle og `swagger.json` | ja |
| Dashboard (Streamlit), der læser API'et | ja |
| Wheel, Docker-image og Compose-fil til API'et og dashboardet | ja |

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

Exit-koden er svaret til cron og scripts: `0` øvelsen bestod, `1` øvelsen fejlede,
`2` drill-filen, Compose-filen eller argumenterne er forkerte, `3` noget i omgivelserne
mangler (fx Docker, restic, en adgangskode i miljøet eller plads på disken), `130` øvelsen blev afbrudt (Ctrl+C, SIGTERM eller en lukket terminal).
Også efter en afbrydelse bliver stakken og sandkassen fjernet, før programmet slutter.

## Installér

Som et program på maskinen, fra en udgivelse på GitHub:

```bash
uv tool install git+https://github.com/BardieJoensen/restoredrill@v1.0.1
restoredrill --version
```

Eller prøv den uden at installere noget, fra TestPyPI. Afhængighederne (httpx, pydantic, rich)
kommer fra det rigtige PyPI, fordi TestPyPI ikke har dem eller kun har meget gamle versioner:

```bash
uvx --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ restoredrill --version
```

Selve øvelserne kører på maskinen, fordi de bruger dens Docker og restic. API'et og
dashboardet kan køre i Docker (se "API og dashboard i Docker" nedenfor).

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

En alarm til telefonen via [ntfy](https://ntfy.sh), når en øvelse fejler:

```toml
[notify]
url = "https://ntfy.sh/mine-drills"   # serveren og emnet
on = "failure"            # eller "always"
token_env = "NTFY_TOKEN"  # kun hvis emnet er beskyttet: navnet på variablen, ikke tokenet
```

Kørslen er gemt, før alarmen sendes. Kan ntfy ikke nås, skrives en advarsel, og exit-koden
er den samme.

Alarmen er valgfri: uden `[notify]` sendes ingen. Exit-koden (`1`, når øvelsen fejler) virker
med alt, der allerede overvåger cron-jobs, fx en mail fra cron, systemd's `OnFailure=` eller
[Healthchecks.io](https://healthchecks.io).

## API

Et skrivebeskyttet HTTP-API over historikken, til dashboardet og andre programmer. Det er
en valgfri del: `uv sync --extra web` (eller `pip install "restoredrill[web]"`).

```bash
export RESTOREDRILL_API_KEY='en-lang-tilfældig-nøgle'
uv run flask --app "restoredrill.api:app_from_environment()" run
curl -H "X-API-Key: $RESTOREDRILL_API_KEY" http://127.0.0.1:5000/api/drills
```

| Metode og sti | Svar |
|---|---|
| `GET /health` | `{"status": "ok"}`, uden nøgle |
| `GET /swagger.json` | Beskrivelsen af API'et (OpenAPI 3), uden nøgle |
| `GET /api/runs?drill=&limit=` | De nyeste kørsler først |
| `GET /api/runs/<id>` | Én kørsel med alle trin; 404, hvis den ikke findes |
| `GET /api/drills` | Hver drill med seneste kørsel og hvornår den sidst bestod |

Uden den rigtige `X-API-Key` svarer `/api` med 401. API'et starter ikke uden
`RESTOREDRILL_API_KEY`, og det kan kun læse: øvelser startes på maskinen, ikke over HTTP.
Alle fejl er JSON (`{"error": "..."}`). En test sammenligner `swagger.json` med appens routes,
så dokumentationen ikke kan glide fra koden.

## Dashboard

Streamlit-sider, der viser hver drill på én side: status (bestod sidst, fejlede, eller har
ikke bestået i 7 dage), hvornår den sidst bestod, og hvor lang tid gendannelsen tog. Vælg en
drill og en kørsel, og se dens trin på siden "run details". Dashboardet læser kun API'et, så
API'et skal køre (se ovenfor).

```bash
export RESTOREDRILL_API_URL=http://127.0.0.1:5000
export RESTOREDRILL_API_KEY='samme nøgle som API'et'
uv run streamlit run src/restoredrill/dashboard/app.py
```

Er API'et nede, svarer det ikke i tide, eller afviser det nøglen, viser siden en besked om
det i stedet for at fejle.

## API og dashboard i Docker

Ét image med både API'et (under gunicorn) og dashboardet, og en Compose-fil, der starter
dem i hver sin container. Historikken bliver monteret skrivebeskyttet, så hverken API'et
eller dashboardet kan ændre den. Begge lytter kun på maskinens egen adresse.

```bash
cp .env.example .env    # udfyld RESTOREDRILL_API_KEY og RESTOREDRILL_HISTORY_DIR
docker compose up --build --wait
curl http://127.0.0.1:5000/health    # API'et
# dashboardet: http://127.0.0.1:8501
docker compose down
```

Mappen med historikken skal kunne læses af alle (fx `chmod 755` på mappen og `644` på
`history.db`), fordi containeren kører som en anden bruger end din.
`.env` er i `.gitignore` og `.dockerignore`, så nøglen hverken kommer i git eller i imaget.
Mangler nøglen, stopper API'et med en besked i stedet for at starte uden.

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

## Kilde: en rclone-remote

En backup, der ligger som almindelige filer et sted, rclone kan nå: en NAS, en sky-tjeneste
eller en anden maskine over sftp. Remoten og adgangen til den står i din egen `rclone.conf`
(`rclone config`), så drill-filen indeholder ingen hemmeligheder.

```toml
[[sources]]
name = "data"
kind = "rclone"
remote = "nas:backups/nextcloud"   # <remote>:<sti>, som i rclone selv
```

Øvelsen læser kun: `rclone size` måler først, hvor meget der skal hentes, så en for lille
disk bliver opdaget, før noget kopieres (exit 3), og `rclone copy` kopierer fra remoten ind i
sandkassen. En remote, der ikke findes, eller en sti, der mangler, giver et fejlet trin med
rclones egen grund. Kræver, at rclone er installeret.

Peger remoten på en mappe på maskinen (typen `local`, også gennem en `alias`), nægter
øvelsen at lave sandkassen inde i den, ligesom for en lokal mappe. En `crypt`- eller
`union`-remote skjuler, hvilken mappe den bruger, så dér skal du selv vælge en arbejdsmappe
uden for backup'en (`--workdir`).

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

En tjeneste, der kun bygges (`build` uden `image`), får sit image slettet sammen med stakken.
Har den skrevet som root i sandkassen, er der så intet image at køre `chown` med, og øvelsen
fejler på oprydningstrinnet. Giv tjenesten et navn med `image: …` ved siden af `build`: så
sletter øvelsen ikke imaget, og oprydningen kan bruge det.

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
