"""Tester de filer, der skal til for at køre restoredrill i Docker: ingen hemmeligheder med."""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent


def lines_of(name: str) -> list[str]:
    """Filens linjer uden tomme linjer og kommentarer."""
    text = (ROOT / name).read_text()
    return [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]


def test_env_example_holds_no_values() -> None:
    for line in lines_of(".env.example"):
        name, _, value = line.partition("=")
        assert value == "", f"{name} has a value in .env.example"


def test_every_variable_compose_uses_is_explained_in_env_example() -> None:
    used = set(re.findall(r"\$\{(\w+)", (ROOT / "compose.yml").read_text()))
    explained = (ROOT / ".env.example").read_text()

    assert used, "compose.yml uses no variables, so this test proves nothing"
    for name in used:
        assert f"{name}=" in explained, f"{name} is used in compose.yml but not in .env.example"


def test_env_is_kept_out_of_git_and_out_of_the_image() -> None:
    assert ".env" in lines_of(".gitignore")
    assert ".env" in lines_of(".dockerignore")


def test_the_api_in_the_image_stops_when_its_key_is_missing() -> None:
    # Uden --preload laver gunicorn appen i hver arbejder og starter en ny, hver gang den
    # gamle stopper. Med --preload stopper gunicorn selv med beskeden. Tier 3 kører imaget.
    command = next(line for line in lines_of("Dockerfile") if line.startswith("CMD"))
    assert '"--preload"' in command
