"""Én kørsel: hvert trin med fase, resultat, tid og besked.

Kørslen er den, brugeren valgte på oversigten. Valget ligger i st.session_state["run_id"].
"""

import streamlit as st

from restoredrill.dashboard.client import ApiClient, ApiError
from restoredrill.results import PHASES

st.set_page_config(page_title="restoredrill: run details", layout="wide")

# Streamlit sletter en widgets værdi fra st.session_state, når en kørsel af scriptet ikke
# viser widget'en, og oversigtens to valg vises ikke her. Sætter vi værdien selv, er den
# ikke længere en widgets værdi, og så bliver den, til brugeren kommer tilbage.
for key in ("drill_filter", "run_id"):
    if key in st.session_state:
        st.session_state[key] = st.session_state[key]

run_id = st.session_state.get("run_id")
if run_id is None:
    st.info("Choose a run on the overview first (the first page in the sidebar).")
    st.stop()

try:
    run = ApiClient.from_environment().run(run_id)
except ApiError as error:
    st.error(str(error))
    st.stop()

if run is None:
    st.info(f"Run {run_id} is not in the history any more.")
    st.stop()

st.title(f"Run {run['id']}: {run['drill']}")
verdict = "✅ passed" if run["passed"] else "❌ failed"
st.markdown(
    f"**{verdict}** in {run['seconds']:.1f} s, "
    f"started {run['started_at'][:19].replace('T', ' ')} UTC"
)

# Tiden pr. fase, som i bevis-rapporten: hvor lang tid tog det at hente, tjekke og rydde op?
columns = st.columns(len(PHASES))
for column, phase in zip(columns, PHASES, strict=True):
    seconds = sum(step["seconds"] for step in run["steps"] if step["phase"] == phase)
    column.metric(phase, f"{seconds:.1f} s")

# Streamlits typer for dataframe nævner pandas-typer, pyright ikke kan se helt ind i.
st.dataframe(  # pyright: ignore[reportUnknownMemberType]
    [
        {
            "Phase": step["phase"],
            "Step": step["name"],
            "Kind": step["kind"],
            "Result": "✅ pass" if step["passed"] else "❌ fail",
            "Time (s)": round(step["seconds"], 2),
            "Details": step["message"],
        }
        for step in run["steps"]
    ],
    hide_index=True,
)
