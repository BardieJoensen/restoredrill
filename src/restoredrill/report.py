"""Bevis-rapporten: én kørsel fra historikken som et Markdown-dokument.

Rapporten er det, man viser en revisor eller en kunde: hvornår blev gendannelsen øvet,
hvad blev tjekket, hvor lang tid tog hver fase, og bestod den. Den bygges kun af det, der står
i historikken, og der står aldrig en adgangskode (se sources.py), så den indeholder heller ingen.
"""

from datetime import UTC, datetime

from restoredrill.results import StoredRun

PHASES = ["fetch", "check", "cleanup"]  # rækkefølgen, de sker i


def build_report(stored: StoredRun) -> str:
    """Lav rapporten for én kørsel som Markdown-tekst."""
    result = stored.result
    verdict = "PASS" if result.passed else "FAIL"
    lines = [
        f"# Drill report: {_cell(result.drill)}",
        "",
        "| | |",
        "|---|---|",
        f"| Run | {stored.id} |",
        f"| Started | {_readable_time(result.started_at)} |",
        f"| Result | **{verdict}** |",
        f"| Total time | {result.seconds:.2f} s |",
        "",
        "## Time per phase",
        "",
        "| Phase | Steps | Passed | Time |",
        "|---|---:|---:|---:|",
    ]
    for phase in PHASES:
        steps = [step for step in result.steps if step.phase == phase]
        passed = sum(1 for step in steps if step.passed)
        seconds = sum(step.seconds for step in steps)
        lines.append(f"| {phase} | {len(steps)} | {passed} | {seconds:.2f} s |")
    lines += [
        "",
        "## Steps",
        "",
        "| # | Phase | Step | Kind | Result | Time | Details |",
        "|---:|---|---|---|---|---:|---|",
    ]
    for number, step in enumerate(result.steps, start=1):
        mark = "pass" if step.passed else "**fail**"
        lines.append(
            f"| {number} | {step.phase} | {_cell(step.name)} | {step.kind} | {mark} "
            f"| {step.seconds:.2f} s | {_cell(step.message)} |"
        )
    return "\n".join(lines) + "\n"


def _readable_time(started_at: str) -> str:
    """Gør "2026-12-15T03:00:00+00:00" til "2026-12-15 03:00:00 UTC"."""
    return datetime.fromisoformat(started_at).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _cell(text: str) -> str:
    """Gør en tekst sikker at sætte i en Markdown-tabel.

    Et | ville starte en ny kolonne, og et linjeskift ville afslutte rækken. splitlines()
    deler ved alle slags linjeskift, også \\r alene.
    """
    return " ".join(text.replace("|", "\\|").splitlines())
