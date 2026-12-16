"""Tester hvert check alene, uden kommandolinje, historik og Docker."""

import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from restoredrill import proc
from restoredrill.checks import ExecCheck, FilesCheck, HttpCheck
from restoredrill.config import ExecCheckConfig, FilesCheckConfig, HttpCheckConfig, StackConfig
from restoredrill.stack import Stack, StackError


def make_check(sandbox: Path, paths: list[str]) -> FilesCheck:
    """Byg et files-check for kilden "data" i sandkassen med de givne stier."""
    config = FilesCheckConfig(name="files", kind="files", source="data", paths=paths)
    return FilesCheck(config, sandbox)


def test_passes_when_every_file_is_there(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").write_text("a")

    outcome = make_check(tmp_path, ["a.txt"]).run()

    assert outcome.passed
    assert "1" in outcome.message


def test_fails_and_names_every_missing_file(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").write_text("a")

    outcome = make_check(tmp_path, ["a.txt", "b.txt", "c/d.txt"]).run()

    assert not outcome.passed
    assert "b.txt" in outcome.message
    assert "c/d.txt" in outcome.message
    assert "a.txt" not in outcome.message


def test_a_folder_does_not_count_as_a_file(tmp_path: Path) -> None:
    (tmp_path / "data" / "db").mkdir(parents=True)

    outcome = make_check(tmp_path, ["db"]).run()

    assert not outcome.passed


def test_a_link_out_of_the_restored_data_does_not_count(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("this file is on the machine, but it did not come from the backup")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "notes.txt").symlink_to(outside)

    outcome = make_check(tmp_path, ["notes.txt"]).run()

    assert not outcome.passed
    assert "outside the restored data" in outcome.message


def test_a_link_through_a_folder_out_of_the_restored_data_does_not_count(tmp_path: Path) -> None:
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "settings.ini").write_text("x")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "config").symlink_to(tmp_path / "elsewhere")

    outcome = make_check(tmp_path, ["config/settings.ini"]).run()

    assert not outcome.passed


def test_a_link_inside_the_restored_data_is_fine(tmp_path: Path) -> None:
    (tmp_path / "data" / "v2").mkdir(parents=True)
    (tmp_path / "data" / "v2" / "app.db").write_text("x")
    (tmp_path / "data" / "current").symlink_to("v2")  # relativt link, som mange apps bruger

    outcome = make_check(tmp_path, ["current/app.db"]).run()

    assert outcome.passed


def test_a_path_the_system_cannot_handle_fails_instead_of_crashing(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "loop").symlink_to("loop")  # et link, der peger på sig selv

    outcome = make_check(tmp_path, ["x" * 300, "loop"]).run()  # 300 tegn er over grænsen på 255

    assert not outcome.passed


class FakeStack(Stack):
    """En stak uden Docker: tjenesten "web" er denne maskine, og exec svarer det, testen vælger."""

    def __init__(self, folder: Path, answer: proc.Finished | None = None) -> None:
        super().__init__(StackConfig(compose_file=folder / "compose.yml"), folder)
        self.answer = answer

    def address(self, service: str) -> str:
        if service != "web":
            raise StackError(f"service '{service}' has no running container")
        return "127.0.0.1"

    def exec(self, service: str, command: list[str], timeout: float) -> proc.Finished:
        if self.answer is None:
            raise StackError("docker compose exec did not finish within 1 s")
        return self.answer


@pytest.fixture
def web_port(tmp_path: Path) -> Iterator[int]:
    """Start en lille webserver på denne maskine, der viser testens mappe, og giv dens port."""
    (tmp_path / "notes.txt").write_text("content of notes.txt\n")
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)  # port 0: systemet vælger en ledig
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def http_check(folder: Path, port: int, **settings: str | int) -> HttpCheck:
    """Byg et http-check mod tjenesten "web" med de givne ekstra indstillinger."""
    values = {"name": "http", "kind": "http", "service": "web", "port": port, **settings}
    return HttpCheck(HttpCheckConfig.model_validate(values), FakeStack(folder))


def test_http_passes_on_the_expected_status_and_content(tmp_path: Path, web_port: int) -> None:
    outcome = http_check(tmp_path, web_port, path="/notes.txt", contains="content of notes").run()

    assert outcome.passed
    assert "200" in outcome.message


def test_http_fails_on_another_status(tmp_path: Path, web_port: int) -> None:
    outcome = http_check(tmp_path, web_port, path="/missing.txt").run()

    assert not outcome.passed
    assert "status 404" in outcome.message


def test_http_fails_when_the_answer_lacks_the_expected_text(tmp_path: Path, web_port: int) -> None:
    outcome = http_check(tmp_path, web_port, path="/notes.txt", contains="other text").run()

    assert not outcome.passed
    assert "other text" in outcome.message


def test_http_fails_when_nothing_answers(tmp_path: Path, web_port: int) -> None:
    # Port 1 er der ingen, der lytter på, så forbindelsen bliver afvist.
    outcome = http_check(tmp_path, 1, timeout_seconds=2).run()

    assert not outcome.passed
    assert "no answer" in outcome.message


def test_http_fails_on_a_path_that_cannot_be_part_of_a_url(tmp_path: Path, web_port: int) -> None:
    outcome = http_check(tmp_path, web_port, path="/notes\n.txt").run()

    assert not outcome.passed
    assert "no answer" in outcome.message


def test_http_fails_when_the_service_has_no_container(tmp_path: Path, web_port: int) -> None:
    outcome = http_check(tmp_path, web_port, service="database").run()

    assert not outcome.passed
    assert "database" in outcome.message


def exec_check(folder: Path, answer: proc.Finished | None, expect: str | None) -> ExecCheck:
    """Byg et exec-check, hvor kommandoen i containeren svarer `answer`."""
    config = ExecCheckConfig(
        name="exec", kind="exec", service="web", command=["count-rows"], expect_stdout=expect
    )
    return ExecCheck(config, FakeStack(folder, answer))


def test_exec_passes_on_the_expected_output(tmp_path: Path) -> None:
    answer = proc.Finished(exit_code=0, stdout="42\n", stderr="")

    assert exec_check(tmp_path, answer, expect="42").run().passed


def test_exec_fails_on_other_output_and_shows_it(tmp_path: Path) -> None:
    answer = proc.Finished(exit_code=0, stdout="0\n", stderr="")

    outcome = exec_check(tmp_path, answer, expect="42").run()

    assert not outcome.passed
    assert "'0'" in outcome.message
    assert "'42'" in outcome.message


def test_exec_fails_on_an_exit_code_other_than_zero(tmp_path: Path) -> None:
    # Outputtet passer, men kommandoen fejlede, og så er svaret ikke til at stole på.
    answer = proc.Finished(exit_code=3, stdout="42\n", stderr="database is locked\n")

    outcome = exec_check(tmp_path, answer, expect="42").run()

    assert not outcome.passed
    assert "exit code 3" in outcome.message
    assert "database is locked" in outcome.message


def test_exec_without_expected_output_passes_on_exit_code_zero(tmp_path: Path) -> None:
    answer = proc.Finished(exit_code=0, stdout="anything\n", stderr="")

    assert exec_check(tmp_path, answer, expect=None).run().passed


def test_exec_fails_when_the_command_could_not_be_run(tmp_path: Path) -> None:
    outcome = exec_check(tmp_path, None, expect=None).run()

    assert not outcome.passed
    assert "did not finish" in outcome.message


def test_exec_without_any_output_says_so(tmp_path: Path) -> None:
    # `test -s fil` svarer kun med exit-koden. Beskeden må ikke ende med et kolon og intet.
    answer = proc.Finished(exit_code=1, stdout="", stderr="")

    outcome = exec_check(tmp_path, answer, expect=None).run()

    assert not outcome.passed
    assert outcome.message == "exit code 1: no output"
