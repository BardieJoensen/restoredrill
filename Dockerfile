# Imaget kører API'et og dashboardet. Selve øvelserne kører på maskinen med `restoredrill run`,
# fordi de skal bruge maskinens Docker og restic. Imaget læser kun historikken.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.8 /uv /bin/uv

WORKDIR /app
# Først kun det, der beskriver afhængighederne: så genbruger Docker laget med de installerede
# pakker, når kun vores egen kode er ændret.
# README.md og LICENSE: pyproject.toml peger på dem, og byggeriet fejler uden dem.
COPY pyproject.toml uv.lock README.md LICENSE ./
# --locked: præcis det, der står i uv.lock. --extra web: Flask, gunicorn og Streamlit.
# --no-dev: ingen testværktøjer i imaget. --no-install-project: vores kode er ikke kopieret endnu.
RUN uv sync --locked --no-dev --extra web --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --extra web

ENV PATH="/app/.venv/bin:$PATH"
# En almindelig bruger og ikke root: API'et og dashboardet skal kun kunne læse.
RUN useradd --create-home --uid 10001 drill
USER drill

EXPOSE 5000 8501
# --preload: appen laves én gang, før arbejderne starter. Mangler RESTOREDRILL_API_KEY,
# stopper gunicorn så med beskeden i stedet for at starte nye arbejdere igen og igen.
CMD ["gunicorn", "--preload", "--bind", "0.0.0.0:5000", "restoredrill.api:app_from_environment()"]
