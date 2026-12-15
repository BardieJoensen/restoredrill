"""Tester, at ingen kode ligger ubrugt: hvert modul bliver importeret eller startet."""

import ast
from pathlib import Path

ROOT = Path(__file__).parent.parent
PACKAGE = ROOT / "src" / "restoredrill"

# Moduler, som et andet program starter, og stedet, der starter dem.
STARTED_FROM = {
    "restoredrill.cli": ("pyproject.toml", "restoredrill.cli:main"),
    "restoredrill.api": ("Dockerfile", "restoredrill.api:app_from_environment()"),
    "restoredrill.dashboard.app": ("compose.yml", "src/restoredrill/dashboard/app.py"),
    # Streamlit viser selv hver fil i pages/ ved siden af app.py som en side.
    "restoredrill.dashboard.pages.run_details": (
        "compose.yml",
        "src/restoredrill/dashboard/app.py",
    ),
}


def module_name(path: Path) -> str:
    """src/restoredrill/dashboard/client.py -> restoredrill.dashboard.client"""
    return ".".join(path.relative_to(ROOT / "src").with_suffix("").parts)


def imported_by_package() -> set[str]:
    """Alle restoredrill-moduler, som en fil i pakken importerer."""
    imported: set[str] = set()
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imported.add(node.module)
                # `from restoredrill import proc` importerer modulet restoredrill.proc
                imported.update(f"{node.module}.{alias.name}" for alias in node.names)
    return imported


def test_every_module_is_imported_or_started() -> None:
    imported = imported_by_package()
    modules = [module_name(path) for path in PACKAGE.rglob("*.py") if path.name != "__init__.py"]

    assert len(modules) > 10, "found too few modules, so the test proves nothing"
    for module in modules:
        if module in STARTED_FROM:
            file, reference = STARTED_FROM[module]
            assert reference in (ROOT / file).read_text(), f"{file} does not start {module}"
        else:
            assert module in imported, f"nothing in the package imports {module}"
