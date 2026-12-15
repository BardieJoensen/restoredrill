"""Tester den ene indgang til programmer uden for Python."""

import sys
import time

import pytest

from restoredrill import proc


def test_returns_exit_code_and_output() -> None:
    script = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)"

    finished = proc.run([sys.executable, "-c", script], timeout=30)

    assert finished.exit_code == 7
    assert finished.stdout == "out\n"
    assert finished.stderr == "err\n"


def test_extra_environment_is_added_to_our_own() -> None:
    script = "import os; print(os.environ['RESTOREDRILL_TEST'], 'PATH' in os.environ)"

    finished = proc.run([sys.executable, "-c", script], timeout=30, env={"RESTOREDRILL_TEST": "x"})

    assert finished.stdout == "x True\n"


def test_a_missing_program_is_a_typed_error() -> None:
    with pytest.raises(proc.ProcError) as error:
        proc.run(["restoredrill-no-such-program"], timeout=30)

    assert "restoredrill-no-such-program" in str(error.value)


def test_a_command_that_takes_too_long_is_stopped() -> None:
    start = time.monotonic()

    with pytest.raises(proc.ProcError) as error:
        proc.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=0.5)

    assert "did not finish" in str(error.value)
    assert time.monotonic() - start < 10
