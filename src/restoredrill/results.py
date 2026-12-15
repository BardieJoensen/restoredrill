"""Resultatet af en øvelse: ét StepResult pr. trin og ét RunResult for hele kørslen.

Det er dataclasses og ikke Pydantic-modeller, fordi programmet selv laver værdierne.
Pydantic bruges der, hvor data kommer udefra og skal valideres (se config.py).

Her står også to ting, flere dele af programmet skal være enige om: faserne, og hvornår en
drill ikke har bestået længe nok til, at det er et problem.
"""

from dataclasses import dataclass

PHASES = ["fetch", "check", "cleanup"]  # et trins fase, i den rækkefølge de sker
STALE_AFTER_DAYS = 7  # en drill, der ikke har bestået i så mange dage, er forældet


@dataclass
class StepResult:
    """Ét trin i en øvelse: en kilde, et check, stakkens start eller en del af oprydningen."""

    phase: str  # en af PHASES
    name: str  # navnet fra drill-filen
    kind: str  # typen fra drill-filen, fx "local" eller "files"
    passed: bool
    message: str
    seconds: float


@dataclass
class RunResult:
    """En hel øvelse: hvilken drill, hvornår, hvor længe og alle trin i rækkefølge."""

    drill: str
    started_at: str  # UTC-tidspunkt i ISO 8601-format
    seconds: float
    steps: list[StepResult]

    @property
    def passed(self) -> bool:
        """Øvelsen er kun bestået, hvis der er trin, og alle trin er bestået.

        all() af en tom liste er True, så en kørsel uden trin skal afvises for sig:
        en øvelse, der ikke har prøvet noget, har ikke bevist noget.
        """
        return len(self.steps) > 0 and all(step.passed for step in self.steps)


@dataclass
class StoredRun:
    """En kørsel, som den står i historikken: dens id og resultatet."""

    id: int
    result: RunResult
