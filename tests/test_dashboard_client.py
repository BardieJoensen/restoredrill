"""Tester dashboardets API-klient med en falsk transport: hver slags fejl får sin egen type."""

from collections.abc import Callable

import httpx
import pytest

from restoredrill.dashboard.client import (
    ApiClient,
    ApiServerError,
    ApiTimeout,
    ApiUnauthorized,
    ApiUnreachable,
)

URL = "http://api.example:5000"


def client_for(handler: Callable[[httpx.Request], httpx.Response]) -> ApiClient:
    """En klient, der taler med `handler` i stedet for et rigtigt API."""
    return ApiClient(URL, "key", transport=httpx.MockTransport(handler))


def answer(status: int, body: object) -> Callable[[httpx.Request], httpx.Response]:
    """En falsk server, der altid svarer med `status` og `body` som JSON."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body)

    return handler


def fail_with(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    """En falsk server, der rejser `error`, som når API'et er nede eller for langsomt."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


def test_drills_are_read_and_the_key_is_sent() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=[{"drill": "nextcloud"}])

    drills = client_for(handler).drills()

    assert drills == [{"drill": "nextcloud"}]
    assert str(requests[0].url) == f"{URL}/api/drills"
    assert requests[0].headers["X-API-Key"] == "key"


def test_runs_send_the_filter_and_the_limit() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=[])

    client_for(handler).runs(drill="nextcloud", limit=5)

    assert requests[0].url.params["drill"] == "nextcloud"
    assert requests[0].url.params["limit"] == "5"


def test_an_unknown_run_is_none() -> None:
    assert client_for(answer(404, {"error": "no run 9"})).run(9) is None


@pytest.mark.parametrize(
    ("handler", "error_type"),
    [
        (fail_with(httpx.ConnectError("connection refused")), ApiUnreachable),
        (fail_with(httpx.ReadTimeout("timed out")), ApiTimeout),
        (answer(401, {"error": "missing or wrong X-API-Key header"}), ApiUnauthorized),
        (answer(500, {"error": "boom"}), ApiServerError),
        (answer(503, {"error": "the history cannot be read"}), ApiServerError),
    ],
    ids=["down", "timeout", "401", "500", "503"],
)
def test_each_failure_has_its_own_type(
    handler: Callable[[httpx.Request], httpx.Response], error_type: type[Exception]
) -> None:
    with pytest.raises(error_type):
        client_for(handler).drills()


def test_an_answer_that_is_not_json_is_a_server_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>a proxy error page</html>")

    with pytest.raises(ApiServerError, match="not JSON"):
        client_for(handler).drills()


def test_the_client_is_made_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESTOREDRILL_API_URL", "http://api:8000/")
    monkeypatch.setenv("RESTOREDRILL_API_KEY", "secret")

    client = ApiClient.from_environment()

    assert client.base_url == "http://api:8000"
    assert client.api_key == "secret"
