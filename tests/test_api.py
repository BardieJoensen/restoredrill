"""Tester det skrivebeskyttede API med Flasks test-klient: ingen server, intet netværk."""

import json
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from restoredrill.api import SWAGGER_FILE, app_from_environment, create_app
from restoredrill.results import RunResult, StepResult
from restoredrill.store import Store

KEY = "test-key-123"
HEADERS = {"X-API-Key": KEY}


def make_result(drill: str, started_at: str, passed: bool) -> RunResult:
    """En kørsel med ét hentetrin og ét check, der består eller fejler."""
    return RunResult(
        drill=drill,
        started_at=started_at,
        seconds=3.0,
        steps=[
            StepResult("fetch", "data", "local", True, "copied 2 file(s)", 1.0),
            StepResult("check", "files", "files", passed, "a.txt: missing", 2.0),
        ],
    )


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """En historik med tre kørsler af to drills. Den nyeste af "nextcloud" fejlede."""
    path = tmp_path / "history.db"
    store = Store(path)
    store.save_run(make_result("nextcloud", "2026-12-13T03:00:00+00:00", True))
    store.save_run(make_result("gitea", "2026-12-14T03:00:00+00:00", True))
    store.save_run(make_result("nextcloud", "2026-12-15T03:00:00+00:00", False))
    store.close()
    return path


@pytest.fixture
def client(db: Path) -> Iterator[FlaskClient]:
    """En test-klient til et API over historikken `db`."""
    yield create_app(db, KEY).test_client()


@pytest.mark.parametrize(
    "path", ["/health", "/swagger.json", "/api/runs", "/api/runs/1", "/api/drills"]
)
def test_every_endpoint_answers_200(client: FlaskClient, path: str) -> None:
    response = client.get(path, headers=HEADERS)

    assert response.status_code == 200
    assert response.is_json


def test_runs_are_listed_newest_first(client: FlaskClient) -> None:
    runs = client.get("/api/runs", headers=HEADERS).get_json()

    assert [(run["id"], run["drill"], run["passed"]) for run in runs] == [
        (3, "nextcloud", False),
        (2, "gitea", True),
        (1, "nextcloud", True),
    ]
    assert "steps" not in runs[0]  # listen er kort; trinnene står under /api/runs/<id>


def test_runs_can_be_filtered_by_drill_and_limited(client: FlaskClient) -> None:
    runs = client.get("/api/runs?drill=nextcloud&limit=1", headers=HEADERS).get_json()

    assert [run["id"] for run in runs] == [3]


# "²" og "٣" (arabisk 3): isdigit godtager "²" og isdecimal "٣"; kun 0-9 er et tal her.
@pytest.mark.parametrize("limit", ["0", "abc", "100000", "²", "٣", "-1"])
def test_a_bad_limit_is_a_json_400(client: FlaskClient, limit: str) -> None:
    response = client.get(f"/api/runs?limit={limit}", headers=HEADERS)

    assert response.status_code == 400
    assert "limit" in response.get_json()["error"]


def test_one_run_has_its_steps(client: FlaskClient) -> None:
    run = client.get("/api/runs/3", headers=HEADERS).get_json()

    assert run["drill"] == "nextcloud"
    assert run["passed"] is False
    assert [step["name"] for step in run["steps"]] == ["data", "files"]
    assert run["steps"][1]["message"] == "a.txt: missing"


def test_drills_show_the_last_run_and_the_last_pass(client: FlaskClient) -> None:
    drills = client.get("/api/drills", headers=HEADERS).get_json()

    assert drills == [
        {
            "drill": "gitea",
            "last_run": {
                "id": 2,
                "drill": "gitea",
                "started_at": "2026-12-14T03:00:00+00:00",
                "seconds": 3.0,
                "passed": True,
            },
            "last_passed_at": "2026-12-14T03:00:00+00:00",
        },
        {
            "drill": "nextcloud",
            "last_run": {
                "id": 3,
                "drill": "nextcloud",
                "started_at": "2026-12-15T03:00:00+00:00",
                "seconds": 3.0,
                "passed": False,
            },
            "last_passed_at": "2026-12-13T03:00:00+00:00",
        },
    ]


def test_an_unknown_run_is_a_json_404(client: FlaskClient) -> None:
    response = client.get("/api/runs/99", headers=HEADERS)

    assert response.status_code == 404
    assert response.get_json() == {"error": "no run 99"}


def test_an_unknown_path_is_a_json_404(client: FlaskClient) -> None:
    response = client.get("/api/nothing-here", headers=HEADERS)

    assert response.status_code == 404
    assert response.is_json


def test_a_run_id_too_large_for_sqlite_is_a_json_404(client: FlaskClient) -> None:
    response = client.get("/api/runs/99999999999999999999", headers=HEADERS)

    assert response.status_code == 404


@pytest.mark.parametrize("path", ["/health", "/swagger.json"])
def test_health_and_the_documentation_need_no_key(client: FlaskClient, path: str) -> None:
    assert client.get(path).status_code == 200


def test_a_drill_that_never_passed_has_no_last_pass(tmp_path: Path) -> None:
    store = Store(tmp_path / "history.db")
    store.save_run(make_result("gitea", "2026-12-14T03:00:00+00:00", False))
    store.close()
    client = create_app(tmp_path / "history.db", KEY).test_client()

    [drill] = client.get("/api/drills", headers=HEADERS).get_json()

    assert drill["last_passed_at"] is None


def test_writing_is_not_allowed(client: FlaskClient) -> None:
    response = client.delete("/api/runs/1", headers=HEADERS)

    assert response.status_code == 405
    assert response.is_json


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}], ids=["no key", "wrong key"])
@pytest.mark.parametrize("path", ["/api/runs", "/api/runs/1", "/api/drills"])
def test_without_the_right_key_is_401(
    client: FlaskClient, path: str, headers: dict[str, str]
) -> None:
    response = client.get(path, headers=headers)

    assert response.status_code == 401
    assert "X-API-Key" in response.get_json()["error"]


def test_an_empty_history_gives_empty_lists(tmp_path: Path) -> None:
    client = create_app(tmp_path / "no-history-yet.db", KEY).test_client()

    assert client.get("/api/runs", headers=HEADERS).get_json() == []
    assert client.get("/api/drills", headers=HEADERS).get_json() == []
    assert client.get("/api/runs/1", headers=HEADERS).status_code == 404
    assert not (tmp_path / "no-history-yet.db").exists()


def test_a_history_that_cannot_be_read_is_a_json_503(tmp_path: Path) -> None:
    broken = tmp_path / "history.db"
    broken.write_text("this is not a SQLite database")
    client = create_app(broken, KEY).test_client()

    response = client.get("/api/runs", headers=HEADERS)

    assert response.status_code == 503
    assert "history" in response.get_json()["error"]


def test_an_unexpected_error_is_a_json_500_without_details(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Flask gør en uventet fejl til en InternalServerError. Den er en HTTPException, så
    # http_error svarer med JSON. Fejlens egen tekst står kun i loggen, ikke i svaret.
    def broken(*args: object, **kwargs: object) -> None:
        raise ValueError("a detail only the log may show")

    monkeypatch.setattr(Store, "runs", broken)
    client = create_app(db, KEY).test_client()

    response = client.get("/api/runs", headers=HEADERS)

    assert response.status_code == 500
    assert "internal error" in response.get_json()["error"]
    assert "only the log" not in response.get_data(as_text=True)


def flask_paths(app: Flask) -> set[tuple[str, str]]:
    """Alle (metode, sti) i appen, med stierne skrevet som i OpenAPI: <int:run_id> -> {run_id}."""
    found: set[tuple[str, str]] = set()
    for rule in app.url_map.iter_rules():
        # <int:run_id> -> {run_id}: alt mellem < og > bliver til navnet efter det sidste kolon.
        path = re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", rule.rule)
        for method in rule.methods or set():
            if method not in ("HEAD", "OPTIONS"):  # dem laver Flask selv til hver route
                found.add((method.lower(), path))
    return found


def swagger_paths() -> set[tuple[str, str]]:
    """Alle (metode, sti), som swagger.json beskriver."""
    document = json.loads(SWAGGER_FILE.read_text())
    return {(method, path) for path, methods in document["paths"].items() for method in methods}


def test_every_route_is_in_swagger_json_and_the_reverse(db: Path) -> None:
    assert flask_paths(create_app(db, KEY)) == swagger_paths()


def test_swagger_json_has_the_version_from_pyproject() -> None:
    # Versionen skrives i hånden begge steder; testen fanger det, hvis den ene bliver glemt.
    pyproject = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
    swagger = json.loads(SWAGGER_FILE.read_text())

    assert swagger["info"]["version"] == pyproject["project"]["version"]


def test_the_api_refuses_to_start_without_its_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESTOREDRILL_API_KEY", raising=False)

    with pytest.raises(SystemExit) as stopped:
        app_from_environment()

    assert "RESTOREDRILL_API_KEY" in str(stopped.value.code)


def test_the_api_starts_with_its_key_and_reads_restoredrill_db(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RESTOREDRILL_API_KEY", KEY)
    monkeypatch.setenv("RESTOREDRILL_DB", str(db))

    client = app_from_environment().test_client()

    assert len(client.get("/api/runs", headers=HEADERS).get_json()) == 3
