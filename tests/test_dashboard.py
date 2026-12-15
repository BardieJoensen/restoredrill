"""Tester dashboardets sider med Streamlits AppTest mod et rigtigt API i en tråd.

AppTest kører siden som et script uden en browser. API'et kører i en tråd på en ledig port,
så siden, klienten og API'et bliver testet sammen, kun uden netværk ud af maskinen.
"""

import socket
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from werkzeug.serving import make_server

from restoredrill.api import create_app
from restoredrill.results import RunResult, StepResult
from restoredrill.store import Store

DASHBOARD = Path(__file__).parent.parent / "src" / "restoredrill" / "dashboard"
KEY = "dashboard-test-key"


def make_result(drill: str, started_at: str, passed: bool) -> RunResult:
    """En kørsel med ét hentetrin og ét check, der består eller fejler."""
    return RunResult(
        drill=drill,
        started_at=started_at,
        seconds=12.5,
        steps=[
            StepResult("fetch", "data", "restic", True, "restored 3 file(s)", 10.0),
            StepResult("check", "important files", "files", passed, "a.txt: missing", 2.5),
        ],
    )


def days_ago(days: float) -> str:
    """Tidspunktet for `days` dage siden, regnet fra nu, så testene ikke bliver gamle."""
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


def serve(db: Path) -> Iterator[str]:
    """Kør API'et over historikken `db` i en tråd, og giv dets adresse videre."""
    server = make_server("127.0.0.1", 0, create_app(db, KEY))  # port 0: en ledig port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


@pytest.fixture
def api_with_history(tmp_path: Path) -> Iterator[str]:
    """Et API med fire kørsler af tre drills: én fejler, én er for gammel og én er i orden."""
    db = tmp_path / "history.db"
    store = Store(db)
    store.save_run(make_result("nextcloud", days_ago(2), True))  # kørsel 1
    store.save_run(make_result("gitea", days_ago(1), True))  # kørsel 2
    store.save_run(make_result("nextcloud", days_ago(0.5), False))  # kørsel 3: fejlede
    # Kørsel 4: bestod for 7½ dage siden. `restoredrill status` kalder den for gammel ved
    # 7 dage, så det skal dashboardet også gøre, selv om der kun er gået 7 hele dage.
    store.save_run(make_result("wiki", days_ago(7.5), True))
    store.close()
    yield from serve(db)


@pytest.fixture
def api_without_history(tmp_path: Path) -> Iterator[str]:
    """Et API, hvor der endnu ingen historik er."""
    yield from serve(tmp_path / "no-history-yet.db")


@pytest.fixture
def dead_api() -> str:
    """En adresse, hvor intet svarer: en port, der var ledig et øjeblik før."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}"


def open_page(monkeypatch: pytest.MonkeyPatch, url: str, page: str = "app.py") -> AppTest:
    """Kør en side af dashboardet mod API'et på `url`."""
    monkeypatch.setenv("RESTOREDRILL_API_URL", url)
    monkeypatch.setenv("RESTOREDRILL_API_KEY", KEY)
    return AppTest.from_file(str(DASHBOARD / page), default_timeout=10)


def all_text(app: AppTest) -> str:
    """Al tekst på siden: overskrifter, markdown, fejl, metrics og tabeller."""
    parts = [element.value for element in app.markdown]
    parts += [element.value for element in app.title] + [element.value for element in app.caption]
    parts += [str(element.value) for element in app.error]
    parts += [str(element.value) for element in app.info]
    parts += [f"{metric.label} {metric.value}" for metric in app.metric]
    parts += [str(element.value) for element in app.dataframe]
    return "\n".join(parts)


def test_the_overview_shows_every_drill(
    monkeypatch: pytest.MonkeyPatch, api_with_history: str
) -> None:
    app = open_page(monkeypatch, api_with_history).run()

    assert not app.exception
    text = all_text(app)
    assert "nextcloud" in text
    assert "gitea" in text
    assert "Failing 1" in text  # nextclouds seneste kørsel fejlede
    assert "Not passed in 7 days 1" in text  # wiki


def test_the_overview_with_an_empty_history_says_so(
    monkeypatch: pytest.MonkeyPatch, api_without_history: str
) -> None:
    app = open_page(monkeypatch, api_without_history).run()

    assert not app.exception
    assert "No drills" in all_text(app)


def test_the_overview_with_the_api_down_shows_an_error(
    monkeypatch: pytest.MonkeyPatch, dead_api: str
) -> None:
    app = open_page(monkeypatch, dead_api).run()

    assert not app.exception
    assert "cannot reach the API" in all_text(app)


def test_the_overview_with_a_wrong_key_shows_an_error(
    monkeypatch: pytest.MonkeyPatch, api_with_history: str
) -> None:
    app = open_page(monkeypatch, api_with_history)
    monkeypatch.setenv("RESTOREDRILL_API_KEY", "wrong")

    app.run()

    assert not app.exception
    assert "API key" in all_text(app)


def test_the_filter_is_kept_and_limits_the_runs(
    monkeypatch: pytest.MonkeyPatch, api_with_history: str
) -> None:
    app = open_page(monkeypatch, api_with_history).run()

    app.selectbox(key="drill_filter").select("gitea").run()

    assert app.session_state["drill_filter"] == "gitea"
    runs_table = str(app.dataframe[-1].value)
    assert "gitea" in runs_table
    assert "nextcloud" not in runs_table


def test_the_detail_page_shows_the_run_chosen_on_the_overview(
    monkeypatch: pytest.MonkeyPatch, api_with_history: str
) -> None:
    app = open_page(monkeypatch, api_with_history).run()
    app.selectbox(key="drill_filter").select("nextcloud").run()
    app.selectbox(key="run_id").select(3).run()

    app.switch_page("pages/run_details.py").run()

    assert not app.exception
    text = all_text(app)
    assert "Run 3: nextcloud" in text
    assert "important files" in text
    assert "a.txt: missing" in text


def test_the_filter_and_the_run_survive_a_visit_to_the_detail_page(
    monkeypatch: pytest.MonkeyPatch, api_with_history: str
) -> None:
    app = open_page(monkeypatch, api_with_history).run()
    app.selectbox(key="drill_filter").select("nextcloud").run()
    app.selectbox(key="run_id").select(1).run()  # ikke den første i listen
    app.switch_page("pages/run_details.py").run()
    app.run()  # brugeren genindlæser detaljesiden

    assert "Run 1: nextcloud" in all_text(app)
    app.switch_page("app.py").run()

    assert app.session_state["drill_filter"] == "nextcloud"
    assert app.session_state["run_id"] == 1


def test_the_detail_page_without_a_chosen_run_says_what_to_do(
    monkeypatch: pytest.MonkeyPatch, api_with_history: str
) -> None:
    detail = open_page(monkeypatch, api_with_history, "pages/run_details.py").run()

    assert not detail.exception
    assert "Choose a run" in all_text(detail)


def test_the_detail_page_with_the_api_down_shows_an_error(
    monkeypatch: pytest.MonkeyPatch, dead_api: str
) -> None:
    detail = open_page(monkeypatch, dead_api, "pages/run_details.py")
    detail.session_state["run_id"] = 3

    detail.run()

    assert not detail.exception
    assert "cannot reach the API" in all_text(detail)
