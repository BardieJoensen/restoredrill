"""Tester alarmen til ntfy med en falsk transport: ingen rigtig server bliver kontaktet."""

import json
from collections.abc import Callable

import httpx
import pytest

from restoredrill.config import NotifyConfig
from restoredrill.notify import send_alert
from restoredrill.results import RunResult, StepResult


def make_result(passed: bool) -> RunResult:
    """En kørsel med ét check, der består eller fejler."""
    return RunResult(
        drill="nextcloud",
        started_at="2026-12-15T03:00:00+00:00",
        seconds=12.0,
        steps=[StepResult("check", "files", "files", passed, "a.txt: missing", 0.1)],
    )


def config(on: str = "failure", token_env: str | None = None) -> NotifyConfig:
    """En ntfy-opsætning, der peger på en adresse, som kun den falske transport kender."""
    return NotifyConfig.model_validate(
        {"url": "https://ntfy.example/drills", "on": on, "token_env": token_env}
    )


class Recorder:
    """En falsk ntfy-server: husker forespørgslerne og svarer med `status`."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status)


def test_a_failed_drill_sends_an_alert_that_names_the_step() -> None:
    server = Recorder()

    warning = send_alert(config(), make_result(passed=False), httpx.MockTransport(server))

    assert warning is None
    [request] = server.requests
    sent = json.loads(request.content)
    assert request.method == "POST"
    assert str(request.url) == "https://ntfy.example/"  # JSON sendes til serverens rod
    assert sent["topic"] == "drills"
    assert sent["title"] == "restoredrill: nextcloud FAILED"
    assert sent["message"] == "files: a.txt: missing"


def test_a_passed_drill_sends_nothing_by_default() -> None:
    server = Recorder()

    send_alert(config(), make_result(passed=True), httpx.MockTransport(server))

    assert server.requests == []


def test_on_always_also_reports_a_pass() -> None:
    server = Recorder()

    send_alert(config(on="always"), make_result(passed=True), httpx.MockTransport(server))

    [request] = server.requests
    assert "passed" in json.loads(request.content)["title"]


def test_the_token_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NTFY_TEST_TOKEN", "tk_secret")
    server = Recorder()

    send_alert(config(token_env="NTFY_TEST_TOKEN"), make_result(False), httpx.MockTransport(server))

    assert server.requests[0].headers["Authorization"] == "Bearer tk_secret"


def test_a_token_variable_that_is_not_set_sends_nothing_and_warns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NTFY_TEST_TOKEN", raising=False)
    server = Recorder()

    warning = send_alert(
        config(token_env="NTFY_TEST_TOKEN"), make_result(False), httpx.MockTransport(server)
    )

    assert warning is not None
    assert "NTFY_TEST_TOKEN is not set" in warning
    assert server.requests == []


def test_a_drill_name_with_danish_letters_is_sent() -> None:
    server = Recorder()
    result = make_result(passed=False)
    result.drill = "øvelse på serveren"

    warning = send_alert(config(), result, httpx.MockTransport(server))

    assert warning is None
    assert (
        json.loads(server.requests[0].content)["title"] == "restoredrill: øvelse på serveren FAILED"
    )


def test_the_warning_shows_the_host_but_not_the_topic() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    warning = send_alert(config(), make_result(False), httpx.MockTransport(refuse))

    assert warning is not None
    assert "ntfy.example" in warning
    assert "drills" not in warning


def raise_error(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    """En falsk transport, der rejser `error`, som når serveren er nede eller for langsom."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


@pytest.mark.parametrize(
    "transport",
    [
        httpx.MockTransport(raise_error(httpx.ConnectError("connection refused"))),
        httpx.MockTransport(raise_error(httpx.ReadTimeout("timed out"))),
        httpx.MockTransport(Recorder(status=500)),
    ],
    ids=["down", "slow", "server error"],
)
def test_a_server_that_fails_gives_a_warning_and_no_exception(
    transport: httpx.MockTransport,
) -> None:
    warning = send_alert(config(), make_result(passed=False), transport)

    assert warning is not None
    assert "could not send the alert" in warning
