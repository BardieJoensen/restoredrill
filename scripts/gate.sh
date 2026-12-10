#!/usr/bin/env bash
# Kvalitetsporten: ét sted, der kører alle tjek. Er porten rød, bliver der ikke committet.
#
#   scripts/gate.sh            alle trin
#   scripts/gate.sh --tier 1   kun de hurtige trin (det, pre-commit kører)
#
# Mangler et program, stopper porten med en fejl. Den springer aldrig et trin over,
# for et trin, der er sprunget over, ligner et bestået trin i en grøn kørsel.

# -e: stop ved første fejl. -u: en ukendt variabel er en fejl. pipefail: fejl i en pipe tæller.
set -euo pipefail
cd "$(dirname "$0")/.."

tier="all"
if [[ "${1:-}" == "--tier" ]]; then
    tier="${2:-}"
fi
if [[ "$tier" != "all" && "$tier" != "1" ]]; then
    echo "usage: scripts/gate.sh [--tier 1]" >&2
    exit 2
fi

need() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "gate: missing prerequisite: $1" >&2
        exit 1
    fi
}

need uv
if [[ "$tier" == "all" ]]; then
    need docker
    need restic
    if ! docker info >/dev/null 2>&1; then
        echo "gate: docker is installed, but the daemon cannot be reached" >&2
        exit 1
    fi
fi

echo "== tier 1: lock file, lint, format, types, unit tests"
uv lock --check                         # uv.lock passer til pyproject.toml
uv run ruff check .                     # fejl og ubrugt kode
uv run ruff format --check .            # ens formatering
uv run pyright                          # typerne hænger sammen
uv run pytest -q -m "not integration"   # de hurtige tests

if [[ "$tier" == "1" ]]; then
    echo "gate: tier 1 green"
    exit 0
fi

echo "== tier 2: integration tests"
# pytest svarer med exit-kode 5, hvis ingen tests blev fundet, så et tomt trin er også rødt.
uv run pytest -q -m integration

echo "gate: all tiers green"
