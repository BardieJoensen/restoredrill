#!/usr/bin/env bash
# Tier 3: virker projektet for en ny bruger? Kører på det, der er committet (HEAD), og
# nægter derfor at køre, hvis der er ændringer, som ikke er committet.
#
#   1. Klon repoet til en tom mappe og kør README'ens kommandoer derfra.
#   2. Byg wheel'et, installér det i et nyt miljø, og kør demoen og API'et fra den installation.
#   3. Start API'et og dashboardet med `docker compose up --wait`, og spørg begge.
#
# Kaldes af scripts/gate.sh. Alt, scriptet laver, fjernes igen, også ved en fejl. Det rører
# aldrig brugerens rigtige historik: hver kommando får --db, og variablerne nedenfor fjernes.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -n "$(git status --porcelain)" ]]; then
    echo "tier3: tests what is committed, and there are uncommitted changes:" >&2
    git status --short >&2
    echo "commit them first, or run scripts/gate.sh --tier 2" >&2
    exit 1
fi

# Variabler i brugerens shell vinder over .env i Compose. De må ikke pege testen på brugerens
# rigtige historik eller image.
unset RESTOREDRILL_API_KEY RESTOREDRILL_DB RESTOREDRILL_HISTORY_DIR RESTOREDRILL_IMAGE \
    RESTOREDRILL_API_PORT RESTOREDRILL_DASHBOARD_PORT RESTOREDRILL_API_URL

work="$(mktemp -d -t restoredrill-tier3-XXXXXX)"
# Navnene begynder ikke med "restoredrill-": det navn bruger øvelsernes egne stakke.
project="drilltier3$(date +%s)$$"
image="$project:test"
compose() {
    docker compose --project-name "$project" "$@"
}
clean_up() {
    # Stakken først, så mappen med historikken ikke er i brug, når den slettes.
    docker rm --force "$project-no-key" >/dev/null 2>&1 || true
    if [[ -f "$work/clone/.env" ]]; then
        (cd "$work/clone" && compose down --volumes --rmi all --timeout 0 >/dev/null 2>&1) || true
    fi
    rm -rf "$work"
}
trap clean_up EXIT

echo "-- clean clone of HEAD"
git clone --quiet "$PWD" "$work/clone"
cd "$work/clone"

echo "-- the README's commands"
history="$work/history/history.db"
uv run --quiet restoredrill --version
uv run --quiet restoredrill run examples/minimal/drill.toml --db "$history" >/dev/null
uv run --quiet restoredrill run examples/stack/drill.toml --db "$history" >/dev/null
uv run --quiet restoredrill demo --db "$history" >/dev/null
set +e
uv run --quiet restoredrill demo --break database --db "$work/broken.db" >/dev/null
code=$?
set -e
if [[ $code -ne 1 ]]; then
    echo "tier3: the demo with a broken backup exited $code, expected 1" >&2
    exit 1
fi
uv run --quiet restoredrill status --db "$history" --max-age-days 1 >/dev/null

echo "-- the wheel in a fresh environment"
uv build --quiet --wheel --out-dir "$work/dist"
wheel="$(echo "$work"/dist/*.whl)"
uv venv --quiet "$work/venv"
uv pip install --quiet --python "$work/venv/bin/python" "restoredrill[web] @ file://$wheel"
expected="restoredrill $(uv version --short)"
actual="$("$work/venv/bin/restoredrill" --version)"
if [[ "$actual" != "$expected" ]]; then
    echo "tier3: the installed wheel says '$actual', expected '$expected'" >&2
    exit 1
fi
"$work/venv/bin/restoredrill" demo --db "$work/wheel-demo.db" >/dev/null
# Filerne, der ikke er Python, skal også være med i wheel'et: swagger.json og dashboardets sider.
"$work/venv/bin/python" - "$work/wheel-demo.db" <<'PY'
import sys
from importlib.resources import files
from pathlib import Path

from restoredrill.api import create_app

package = files("restoredrill")
assert package.joinpath("dashboard", "pages", "run_details.py").is_file(), "dashboard pages missing"
client = create_app(Path(sys.argv[1]), "key").test_client()
assert client.get("/swagger.json").status_code == 200, "swagger.json missing from the wheel"
assert client.get("/api/drills", headers={"X-API-Key": "key"}).get_json()[0]["drill"] == "demo"
PY

echo "-- docker compose: API and dashboard"
key="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
# To ledige porte på én gang, så de ikke kan blive den samme.
read -r api_port dashboard_port < <(python3 -c '
import socket
first, second = socket.socket(), socket.socket()
first.bind(("127.0.0.1", 0))
second.bind(("127.0.0.1", 0))
print(first.getsockname()[1], second.getsockname()[1])
')
chmod 755 "$work/history"
chmod 644 "$history"
cat > .env <<ENV
RESTOREDRILL_API_KEY=$key
RESTOREDRILL_HISTORY_DIR=$work/history
RESTOREDRILL_API_PORT=$api_port
RESTOREDRILL_DASHBOARD_PORT=$dashboard_port
RESTOREDRILL_IMAGE=$image
ENV
if ! compose up --build --wait --quiet-pull >"$work/up.log" 2>&1; then
    tail -30 "$work/up.log" >&2
    compose logs --tail 30 >&2
    echo "tier3: docker compose up --wait failed" >&2
    exit 1
fi
curl --fail --silent --show-error "http://127.0.0.1:$api_port/health" >/dev/null
curl --fail --silent --show-error "http://127.0.0.1:$dashboard_port/_stcore/health" >/dev/null
drills="$(curl --fail --silent --show-error -H "X-API-Key: $key" "http://127.0.0.1:$api_port/api/drills")"
if [[ "$drills" != *'"drill":"demo"'* ]]; then
    echo "tier3: the API in the container does not show the demo drill: $drills" >&2
    exit 1
fi
status="$(curl --silent --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:$api_port/api/drills")"
if [[ "$status" != "401" ]]; then
    echo "tier3: the API in the container answered $status without a key, expected 401" >&2
    exit 1
fi
# Dashboardets egen vej til API'et: dets adresse og nøgle, inde fra dets container.
seen="$(compose exec -T dashboard python -c \
    'from restoredrill.dashboard.client import ApiClient; print(len(ApiClient.from_environment().drills()))')"
if [[ "$seen" -lt 1 ]]; then
    echo "tier3: the dashboard container sees $seen drills through the API" >&2
    exit 1
fi
if ! docker run --rm "$image" test ! -e /app/.env; then
    echo "tier3: .env was copied into the image" >&2
    exit 1
fi

echo "-- the image without an API key stops with a message"
set +e
no_key="$(timeout 60 docker run --name "$project-no-key" "$image" 2>&1)"
code=$?
set -e
if [[ $code -eq 0 || $code -eq 124 || "$no_key" != *"RESTOREDRILL_API_KEY is not set"* ]]; then
    echo "tier3: without a key the API should stop with a message; exit $code, output:" >&2
    echo "$no_key" | tail -5 >&2
    exit 1
fi

echo "tier3: a new user can clone, install and run it"
