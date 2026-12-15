"""Alarmen: en besked til ntfy, når en øvelse er fejlet (eller altid, hvis man vil).

ntfy (https://ntfy.sh) tager imod en almindelig HTTP POST og sender den videre som en
notifikation til telefonen. En alarm, der ikke kan sendes, må aldrig ændre øvelsens resultat:
kørslen er gemt, før alarmen sendes, og en fejl her bliver kun til en advarsel.
"""

import os

import httpx

from restoredrill.config import NotifyConfig
from restoredrill.results import RunResult

TIMEOUT = 10  # sekunder: en alarm må ikke kunne hænge en øvelse fra cron


def send_alert(
    config: NotifyConfig, result: RunResult, transport: httpx.BaseTransport | None = None
) -> str | None:
    """Send en alarm om `result`, hvis opsætningen beder om det.

    Returnerer None, når alt gik godt eller der intet skulle sendes, og ellers en advarsel som
    tekst. `transport` er kun til tests: en falsk server i stedet for den rigtige (None).
    """
    if result.passed and config.on == "failure":
        return None
    url = httpx.URL(config.url)
    headers: dict[str, str] = {}
    if config.token_env is not None:
        token = os.environ.get(config.token_env, "")
        if token == "":
            return f"no alert was sent: the variable {config.token_env} is not set"
        headers["Authorization"] = f"Bearer {token}"
    # ntfy tager imod JSON på serverens rod, med emnet som et felt. Som JSON kan titlen
    # indeholde fx æøå; i en HTTP-header må den kun indeholde ASCII.
    server_path, _, topic = url.path.rstrip("/").rpartition("/")
    message = {
        "topic": topic,
        "title": f"restoredrill: {result.drill} {'passed' if result.passed else 'FAILED'}",
        "message": _body(result),
        "priority": 3 if result.passed else 4,  # 3 er normal, 4 er høj
        "tags": ["white_check_mark" if result.passed else "rotating_light"],
    }
    try:
        with httpx.Client(transport=transport, timeout=TIMEOUT) as client:
            response = client.post(
                url.copy_with(path=server_path + "/"), json=message, headers=headers
            )
            response.raise_for_status()  # en fejlkode fra serveren (4xx, 5xx) er også en fejl
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        # Forbindelsen blev afvist, svaret kom ikke i tide, eller serveren svarede med en fejl.
        # Kun værtens navn vises: emnet i adressen kan være hemmeligt.
        return f"could not send the alert to {url.host}: {error}"
    return None


def _body(result: RunResult) -> str:
    """Beskedens tekst: de trin, der fejlede, eller en kort bekræftelse."""
    failed = [f"{step.name}: {step.message}" for step in result.steps if not step.passed]
    if not failed:
        return f"All {len(result.steps)} steps passed in {result.seconds:.0f} s."
    return "\n".join(failed)
