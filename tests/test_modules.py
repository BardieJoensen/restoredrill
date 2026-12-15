"""Tester, at ingen kode ligger ubrugt: hvert modul kan nås fra et sted, programmet startes."""

import ast
from pathlib import Path

ROOT = Path(__file__).parent.parent
PACKAGE = ROOT / "src" / "restoredrill"

# Modulerne, som et andet program starter, og filen, der starter dem.
STARTED_FROM = {
    "restoredrill.cli": ("pyproject.toml", "restoredrill.cli:main"),
    "restoredrill.api": ("Dockerfile", "restoredrill.api:app_from_environment()"),
    "restoredrill.dashboard.app": ("compose.yml", "src/restoredrill/dashboard/app.py"),
}
# Streamlit viser selv hver fil i pages/ ved siden af app.py som en side.
PAGES = PACKAGE / "dashboard" / "pages"


def module_name(path: Path) -> str:
    """src/restoredrill/dashboard/client.py -> restoredrill.dashboard.client"""
    return ".".join(path.relative_to(ROOT / "src").with_suffix("").parts)


def imports_of(path: Path) -> set[str]:
    """De moduler, filen importerer, også `from restoredrill import proc` og relative imports."""
    package = module_name(path).rsplit(".", 1)[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level > 0:  # from . import x / from .x import y
                parent = package.rsplit(".", node.level - 1)[0] if node.level > 1 else package
                base = f"{parent}.{base}" if base else parent
            found.add(base)
            found.update(f"{base}.{alias.name}" for alias in node.names)
    return found


def test_every_module_can_be_reached_from_where_the_program_starts() -> None:
    files = {module_name(path): path for path in PACKAGE.rglob("*.py")}
    modules = {name for name in files if not name.endswith("__init__")}
    assert len(modules) > 10, "found too few modules, so the test proves nothing"

    # Hvert startsted skal findes, og noget skal stadig starte det.
    start: set[str] = set()
    for module, (file, reference) in STARTED_FROM.items():
        assert module in modules, f"{module} is listed as started, but does not exist"
        assert reference in (ROOT / file).read_text(), f"{file} does not start {module}"
        start.add(module)
    start.update(module_name(path) for path in PAGES.glob("*.py"))

    # Følg imports fra startstederne. Et modul, som kun død kode importerer, bliver ikke nået.
    reached: set[str] = set()
    waiting = list(start)
    while waiting:
        module = waiting.pop()
        if module in reached or module not in files:
            continue
        reached.add(module)
        waiting.extend(imports_of(files[module]))

    assert modules - reached == set(), "nothing that runs uses these modules"
