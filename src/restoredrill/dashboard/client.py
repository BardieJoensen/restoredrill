"""Dashboardets klient til API'et. Enhver fejl bliver til en ApiError med en besked, siden kan vise.

Dashboardet læser aldrig historik-filen selv. Det spørger API'et over HTTP, så det kan køre
i sin egen container og kun kender API'ets adresse og nøgle.
"""

import os
from typing import Any

import httpx

TIMEOUT = 5  # sekunder: en side, der venter længere, føles død


class ApiError(Exception):
    """API'et kunne ikke give et svar: det kører ikke, svarer ikke i tide, afviser nøglen eller
    svarer med en fejl. Beskeden siger hvilket og kan vises direkte."""


class ApiClient:
    """Henter drills og kørsler fra restoredrills API."""

    def __init__(
        self, base_url: str, api_key: str, transport: httpx.BaseTransport | None = None
    ) -> None:
        """`transport` er kun til tests: en falsk server i stedet for den rigtige (None)."""
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.transport = transport

    @classmethod
    def from_environment(cls) -> "ApiClient":
        """Lav en klient ud fra RESTOREDRILL_API_URL og RESTOREDRILL_API_KEY."""
        url = os.environ.get("RESTOREDRILL_API_URL", "http://127.0.0.1:5000")
        return cls(url, os.environ.get("RESTOREDRILL_API_KEY", ""))

    def drills(self) -> list[dict[str, Any]]:
        """Hver drill med dens seneste kørsel og hvornår den sidst bestod."""
        return self._get("/api/drills", {})

    def runs(self, drill: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """De nyeste kørsler først, eventuelt kun for én drill."""
        params: dict[str, str | int] = {"limit": limit}
        if drill is not None:
            params["drill"] = drill
        return self._get("/api/runs", params)

    def run(self, run_id: int) -> dict[str, Any] | None:
        """Én kørsel med alle dens trin, eller None, hvis API'et ikke kender den."""
        return self._get(f"/api/runs/{run_id}", {}, missing_is_none=True)

    def _get(self, path: str, params: dict[str, str | int], missing_is_none: bool = False) -> Any:
        """Send én GET og lav enhver fejl om til en ApiError."""
        url = f"{self.base_url}{path}"
        try:
            with httpx.Client(transport=self.transport, timeout=TIMEOUT) as client:
                response = client.get(url, params=params, headers={"X-API-Key": self.api_key})
        except httpx.TimeoutException as error:
            raise ApiError(f"the API at {self.base_url} did not answer in time") from error
        except httpx.HTTPError as error:
            raise ApiError(f"cannot reach the API at {self.base_url}: {error}") from error
        if response.status_code == 404 and missing_is_none:
            return None
        if response.status_code == 401:
            raise ApiError("the API refused the API key (RESTOREDRILL_API_KEY)")
        if response.status_code != 200:
            raise ApiError(f"the API answered {response.status_code}: {response.text[:200]}")
        try:
            return response.json()
        except ValueError as error:
            raise ApiError(f"the API's answer from {url} is not JSON") from error
