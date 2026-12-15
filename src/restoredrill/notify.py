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
    headers = {
        # ntfy læser titel, prioritet og tags fra disse headers.
        "Title": f"restoredrill: {result.drill} {'passed' if result.passed else 'FAILED'}",
        "Priority": "default" if result.passed else "high",
        "Tags": "white_check_mark" if result.passed else "rotating_light",
    }
    if config.token_env is not None:
        headers["Authorization"] = f"Bearer {os.environ.get(config.token_env, '')}"
    try:
        with httpx.Client(transport=transport, timeout=TIMEOUT) as client:
            response = client.post(config.url, content=_body(result).encode(), headers=headers)
            response.raise_for_status()  # en fejlkode fra serveren (4xx, 5xx) er også en fejl
    except httpx.HTTPError as error:
        # Forbindelsen blev afvist, svaret kom ikke i tide, eller serveren svarede med en fejl.
        return f"could not send the alert to {config.url}: {error}"
    return None


def _body(result: RunResult) -> str:
    """Beskedens tekst: de trin, der fejlede, eller en kort bekræftelse."""
    failed = [f"{step.name}: {step.message}" for step in result.steps if not step.passed]
    if not failed:
        return f"All {len(result.steps)} steps passed in {result.seconds:.0f} s."
    return "\n".join(failed)
