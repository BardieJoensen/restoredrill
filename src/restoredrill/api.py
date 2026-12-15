"""Et skrivebeskyttet HTTP-API over historikken, til dashboardet og andre programmer.

Øvelser startes på maskinen med `restoredrill run`, ikke over HTTP, så API'et kan kun læse.
Alle kald under /api kræver headeren X-API-Key. /health og /swagger.json er åbne, så Docker
kan se, om API'et lever, og man kan læse dokumentationen uden en nøgle.

Kør det under udvikling:
    RESTOREDRILL_API_KEY=hemmelig uv run flask --app "restoredrill.api:app_from_environment()" run
I drift kører det under gunicorn med --preload: så laves appen én gang, før arbejderne starter,
og mangler nøglen, stopper gunicorn med beskeden i stedet for at starte arbejdere igen og igen.
"""

import hmac
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from flask import Flask, request
from werkzeug.exceptions import HTTPException

from restoredrill.results import StoredRun
from restoredrill.store import Store, default_db_path

API_KEY_VARIABLE = "RESTOREDRILL_API_KEY"
SWAGGER_FILE = Path(__file__).parent / "swagger.json"
OPEN_PATHS = ("/health", "/swagger.json")  # kræver ingen nøgle
MAX_LIMIT = 500  # så mange kørsler må man højst bede om på én gang
LARGEST_ID = 2**63 - 1  # det største heltal, SQLite kan gemme


def app_from_environment() -> Flask:
    """Lav appen ud fra miljøvariablerne. Det er den, gunicorn starter i Docker-imaget.

    Uden en nøgle starter API'et ikke: et API uden nøgle ville vise historikken for alle.
    """
    api_key = os.environ.get(API_KEY_VARIABLE, "")
    if api_key == "":
        # SystemExit med en tekst: Python skriver teksten og slutter, uden en traceback.
        raise SystemExit(f"error: {API_KEY_VARIABLE} is not set; the API will not start without it")
    return create_app(default_db_path(), api_key)


def create_app(db_path: Path, api_key: str) -> Flask:
    """Lav en Flask-app, der læser historikken i `db_path` og kræver nøglen `api_key`.

    En fabrik i stedet for én fast app: testene kan lave en app med deres egen historik og nøgle.
    """
    app = Flask(__name__, static_folder=None)  # API'et har ingen statiske filer at vise

    @app.before_request
    def require_key() -> tuple[dict[str, str], int] | None:
        """Kører før hvert kald. Et svar herfra stopper kaldet; None lader det fortsætte."""
        if request.path in OPEN_PATHS:
            return None
        given = request.headers.get("X-API-Key", "")
        # compare_digest bruger lige lang tid, uanset hvor mange tegn der passer, så nøglen
        # ikke kan gættes et tegn ad gangen ved at måle svartiden.
        if not hmac.compare_digest(given.encode(), api_key.encode()):
            return {"error": "missing or wrong X-API-Key header"}, 401
        return None

    @app.get("/health")
    def health() -> dict[str, str]:
        """Svarer, så længe API'et kører. Docker's healthcheck spørger her."""
        return {"status": "ok"}

    @app.get("/swagger.json")
    def swagger() -> dict[str, Any]:
        """Beskrivelsen af API'et (OpenAPI), til Swagger Editor, Postman og lignende."""
        return json.loads(SWAGGER_FILE.read_text())

    @app.get("/api/runs")
    def list_runs() -> tuple[dict[str, str], int] | list[dict[str, Any]]:
        """De nyeste kørsler først. ?drill=<navn>: kun én drill. ?limit=<tal>: højst så mange."""
        # Læst som tekst og tjekket her: Flasks type=int ville stille bruge standardværdien,
        # hvis teksten ikke er et tal, og så ville en stavefejl give et svar uden fejl.
        text = request.args.get("limit", "50")
        # isdecimal og isascii: kun 0-9. isdigit alene ville godtage fx "²", som int() afviser.
        if not (text.isascii() and text.isdecimal()) or not 1 <= int(text) <= MAX_LIMIT:
            return {"error": f"limit must be a whole number from 1 to {MAX_LIMIT}"}, 400
        limit = int(text)
        store = _open(db_path)
        if store is None:
            return []
        try:
            runs = store.runs(limit, request.args.get("drill"))
        finally:
            store.close()
        return [_summary(stored) for stored in runs]

    @app.get("/api/runs/<int:run_id>")
    def get_run(run_id: int) -> tuple[dict[str, str], int] | dict[str, Any]:
        """Én kørsel med alle dens trin."""
        # Et id, der er større, end SQLite kan gemme, kan ikke findes, og sqlite3 ville fejle.
        store = _open(db_path) if run_id <= LARGEST_ID else None
        stored = None
        if store is not None:
            try:
                stored = store.run(run_id)
            finally:
                store.close()
        if stored is None:
            return {"error": f"no run {run_id}"}, 404
        steps = [vars(step) for step in stored.result.steps]  # vars(): en dataclass som dict
        return {**_summary(stored), "steps": steps}

    @app.get("/api/drills")
    def list_drills() -> list[dict[str, Any]]:
        """Hver drill med dens seneste kørsel, og hvornår den sidst bestod. Til oversigten."""
        store = _open(db_path)
        if store is None:
            return []
        try:
            drills: list[dict[str, Any]] = []
            for drill in store.drills():
                last_run = store.runs(limit=1, drill=drill)[0]
                last_pass = store.last_passed(drill)
                drills.append(
                    {
                        "drill": drill,
                        "last_run": _summary(last_run),
                        "last_passed_at": None
                        if last_pass is None
                        else last_pass.result.started_at,
                    }
                )
            return drills
        finally:
            store.close()

    @app.errorhandler(HTTPException)
    def http_error(error: HTTPException) -> tuple[dict[str, str], int]:
        """Flasks egne fejl (fx 404 for en ukendt sti, 405 for POST) som JSON og ikke HTML."""
        return {"error": str(error.description)}, error.code or 500

    @app.errorhandler(sqlite3.Error)
    def history_error(error: sqlite3.Error) -> tuple[dict[str, str], int]:
        """Historikken findes, men kan ikke læses: 503, tjenesten kan ikke svare lige nu."""
        return {"error": f"the history cannot be read: {error}"}, 503

    return app


def _open(db_path: Path) -> Store | None:
    """Åbn historikken til læsning, eller returnér None, hvis der ingen historik er endnu."""
    if not db_path.exists():
        return None
    return Store(db_path, read_only=True)


def _summary(stored: StoredRun) -> dict[str, Any]:
    """En kørsel uden trin, som JSON-venlig dict."""
    result = stored.result
    return {
        "id": stored.id,
        "drill": result.drill,
        "started_at": result.started_at,
        "seconds": result.seconds,
        "passed": result.passed,
    }
