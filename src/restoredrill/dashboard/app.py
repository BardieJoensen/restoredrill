"""Oversigten: hver drill på én side, og de seneste kørsler, filtreret på en drill.

Kør:  uv run streamlit run src/restoredrill/dashboard/app.py
Kræver et kørende API (RESTOREDRILL_API_URL) og dets nøgle (RESTOREDRILL_API_KEY).

Streamlit kører hele scriptet forfra, hver gang brugeren ændrer noget. Det, der skal huskes
mellem kørslerne (den valgte drill og den valgte kørsel), ligger i st.session_state.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import streamlit as st

from restoredrill.dashboard.client import ApiClient, ApiError
from restoredrill.results import STALE_AFTER_DAYS  # samme grænse som `restoredrill status`

ALL = "All drills"
FAILING, STALE, OK = "❌ failing", "⚠️ stale", "✅ ok"  # statusserne i tabellen og tællingen

st.set_page_config(page_title="restoredrill", layout="wide")
st.title("restoredrill")

client = ApiClient.from_environment()
st.caption(f"Restore drills, as the API at {client.base_url} reports them.")

try:
    drills = client.drills()
except ApiError as error:
    st.error(str(error))
    st.stop()  # resten af siden giver ingen mening uden data

if not drills:
    st.info("No drills in the history yet. Run one with `restoredrill run <drill file>`.")
    st.stop()


def days_since(timestamp: str | None) -> int | None:
    """Hele dage siden `timestamp` (ISO 8601), eller None, hvis der ikke er et tidspunkt."""
    if timestamp is None:
        return None
    return (datetime.now(UTC) - datetime.fromisoformat(timestamp)).days


def status_of(drill: dict[str, Any]) -> str:
    """Kort status til tabellen: fejlede sidst, for gammel eller i orden."""
    if not drill["last_run"]["passed"]:
        return FAILING
    # Samme regel som `restoredrill status`: mere end 7 dage, også 7 dage og 12 timer.
    last_passed = datetime.fromisoformat(drill["last_passed_at"])
    if datetime.now(UTC) - last_passed > timedelta(days=STALE_AFTER_DAYS):
        return STALE
    return OK


statuses = [status_of(drill) for drill in drills]
total, failing, stale = st.columns(3)
total.metric("Drills", len(drills))
failing.metric("Failing", statuses.count(FAILING))
stale.metric(f"Not passed in {STALE_AFTER_DAYS} days", statuses.count(STALE))

st.subheader("Every drill")
# Streamlits typer for dataframe nævner pandas-typer, pyright ikke kan se helt ind i.
st.dataframe(  # pyright: ignore[reportUnknownMemberType]
    [
        {
            "Drill": drill["drill"],
            "Status": status,
            "Last run (UTC)": drill["last_run"]["started_at"][:16].replace("T", " "),
            "Recovery time (s)": round(drill["last_run"]["seconds"], 1),
            "Last passed, days ago": days_since(drill["last_passed_at"]),
        }
        for drill, status in zip(drills, statuses, strict=True)
    ],
    hide_index=True,
)

st.subheader("Latest runs")
# key="drill_filter": Streamlit gemmer valget i st.session_state, så det overlever, at
# scriptet kører forfra. Siden "run details" sørger for, at det også overlever et besøg der.
names = [ALL] + [drill["drill"] for drill in drills]
chosen = st.selectbox("Drill", names, key="drill_filter")
try:
    runs = client.runs(drill=None if chosen == ALL else chosen, limit=50)
except ApiError as error:
    st.error(str(error))
    st.stop()

st.dataframe(  # pyright: ignore[reportUnknownMemberType]
    [
        {
            "Run": run["id"],
            "Drill": run["drill"],
            "Started (UTC)": run["started_at"][:16].replace("T", " "),
            "Time (s)": round(run["seconds"], 1),
            "Result": "✅ pass" if run["passed"] else "❌ fail",
        }
        for run in runs
    ],
    hide_index=True,
)

# Den valgte kørsel gemmes i st.session_state["run_id"], og siden "run details" læser den.
st.selectbox(
    "Show the steps of run",
    [run["id"] for run in runs],
    key="run_id",
    format_func=lambda run_id: f"Run {run_id}",
)
st.page_link("pages/run_details.py", label="Open the run's steps", icon="🔎")
