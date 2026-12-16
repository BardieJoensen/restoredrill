# restoredrill: reference

Alt, hvad en drill-fil kan indeholde, og hvordan alarmen, API'et og dashboardet bruges.
[README.md](README.md) viser, hvad programmet er, og hvordan du kommer i gang.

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

De images, Compose bygger til øvelsen (`build` uden `image`), bliver slettet til sidst, efter
sandkassen, så `chown` også kan køre i dem. Et image med eget navn fra `image:` bliver liggende.

Reglerne fanger det, en Compose-fil kopieret fra driften typisk indeholder. De er ikke et
værn mod en fil, der er skrevet for at bryde ud: `devices`, `pid: host` og lignende bliver
ikke undersøgt, og et image, der bygges (`build`), har netværk, mens det bygges. Filer fra
`configs` og `secrets` er tilladt, fordi de er indstillinger, som tjenesten kun kan læse.

Staks-øvelser kræver Docker Engine på Linux. Docker Desktop (macOS, Windows) kan ikke nå en
containers adresse fra værten, så dér stopper øvelsen med exit 3 og en besked.

## Alarm til ntfy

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
