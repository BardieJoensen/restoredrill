#!/usr/bin/env bash
# Tier 3: virker projektet for en ny bruger? Kører på det, der er committet (HEAD).
#
#   1. Klon repoet til en tom mappe og kør README'ens kommandoer derfra.
#   2. Byg wheel'et, installér det i et nyt miljø, og kør demoen fra den installation.
#   3. Start API'et og dashboardet med `docker compose up --wait`, og spørg begge.
#
# Kaldes af scripts/gate.sh --tier 3. Alt, scriptet laver, fjernes igen, også ved en fejl.
set -euo pipefail
cd "$(dirname "$0")/.."

work="$(mktemp -d -t restoredrill-tier3-XXXXXX)"
# Navnene begynder ikke med "restoredrill-": det navn bruger øvelsernes egne stakke.
project="drilltier3$(basename "$work" | tr -dc 'a-z0-9' | tail -c 8)"
image="$project:test"
clean_up() {
    # Stakken først, så mappen med historikken ikke er i brug, når den slettes.
    docker rm --force "$project-no-key" >/dev/null 2>&1 || true
    if [[ -f "$work/clone/.env" ]]; then
        (cd "$work/clone" && docker compose --project-name "$project" down --volumes --rmi all --timeout 0 >/dev/null 2>&1) || true
    fi
    rm -rf "$work"
}
trap clean_up EXIT

echo "-- clean clone of HEAD"
git clone --quiet "$PWD" "$work/clone"
cd "$work/clone"

echo "-- the README's commands"
uv run --quiet restoredrill --version
uv run --quiet restoredrill run examples/minimal/drill.toml --db "$work/history/history.db" >/dev/null
uv run --quiet restoredrill demo --db "$work/history/history.db" >/dev/null
uv run --quiet restoredrill status --db "$work/history/history.db" --max-age-days 1 >/dev/null

echo "-- the wheel in a fresh environment"
uv build --quiet --wheel --out-dir "$work/dist"
uv venv --quiet "$work/venv"
uv pip install --quiet --python "$work/venv/bin/python" "$work"/dist/*.whl
expected="restoredrill $(uv version --short)"
actual="$("$work/venv/bin/restoredrill" --version)"
if [[ "$actual" != "$expected" ]]; then
    echo "tier3: the installed wheel says '$actual', expected '$expected'" >&2
    exit 1
fi
"$work/venv/bin/restoredrill" demo --db "$work/wheel-demo.db" >/dev/null

echo "-- docker compose: API and dashboard"
key="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
api_port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
dashboard_port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
chmod 755 "$work/history"
chmod 644 "$work/history/history.db"
cat > .env <<ENV
RESTOREDRILL_API_KEY=$key
RESTOREDRILL_HISTORY_DIR=$work/history
RESTOREDRILL_API_PORT=$api_port
RESTOREDRILL_DASHBOARD_PORT=$dashboard_port
RESTOREDRILL_IMAGE=$image
ENV
docker compose --project-name "$project" up --build --wait --quiet-pull >/dev/null 2>&1 || {
    docker compose --project-name "$project" logs --tail 30 >&2
    echo "tier3: docker compose up --wait failed" >&2
    exit 1
}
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
