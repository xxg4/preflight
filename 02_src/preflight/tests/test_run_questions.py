"""run_questions.py: Agent 2's hand-run command, which asks a founder the questions and saves the answers with the scan.

It reaches a scan only through run_scan.scan_target, so these tests hold it to run_scan.py's own rules for a URL, and
check that it has no git or network code of its own. The founder's keyboard is scripted, and a scripted run shows what
was typed, so its transcript reads as a person would see it. Its output survives a stream that isn't UTF-8, and so does
what the founder types.

No test calls OpenAI (conftest.py removes the key, and the child processes here don't inherit one), and no test runs
git: run_scan's git is replaced for every test here.
"""

import ast
import builtins
import codecs
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import run_questions
import run_scan
from clarify_helpers import AGENT_1_KEYS, FOUNDER_ANSWERS, FOUNDER_TYPES
from helpers import BROKEN_SHOP, CLEAN_SHOP_JS
from scanner import agent, keywords

from clarify.agent import generate_questions

RUN_QUESTIONS = Path(run_questions.__file__).resolve()
URL = "https://github.com/miguelgrinberg/microblog"
COMMIT = "a975ef64864354867c88e0ed3a17ba7d17dca752"
SAVED = "broken_shop.preflight.json"
PURPOSE_IN_ARABIC = "إنشاء حسابات العملاء وتتبع الطلبات"


@pytest.fixture(autouse=True)
def no_git(monkeypatch):
    """git fails any test here that runs it, so no test clones anything over the network."""
    monkeypatch.setattr(run_scan, "_run", lambda command, **options: pytest.fail(f"git was run: {command}"))


def typing(monkeypatch, *lines: str) -> None:
    """The founder's keyboard: each line typed in turn, then the input ends."""
    typed = "".join(f"{line}\n" for line in lines).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(typed), encoding="utf-8"))


def saved(folder: Path, name: str = SAVED) -> dict:
    return json.loads((folder / name).read_text(encoding="utf-8"))


def no_question_asked(monkeypatch) -> None:
    monkeypatch.setattr(run_questions.terminal, "ask", lambda *args, **options: pytest.fail("a question was asked"))


# ---------------------------------------------------------------------------
# Scan, ask, record, save
# ---------------------------------------------------------------------------

def test_it_scans_asks_records_and_saves_the_whole_state(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    typing(monkeypatch, *FOUNDER_TYPES)

    assert run_questions.main([str(BROKEN_SHOP)]) == 0

    state = saved(tmp_path)
    asked = generate_questions(agent.scan_repo(BROKEN_SHOP))
    assert list(state) == [*AGENT_1_KEYS, "questions", "question_status", "answers"]
    assert {key: state[key] for key in asked} == asked  # the scan and the questions, exactly as the agents made them
    assert state["answers"] == FOUNDER_ANSWERS
    out = capsys.readouterr().out
    assert "Why we ask: No code can show these" in out  # shown in full unless --brief
    assert "Found in your code at: the same places as question 2\n" in out  # not four places read twice
    assert out.endswith(f"\nSaved to {SAVED}: 5 questions, 8 of 9 parts answered, 1 skipped.\n")


def test_brief_shows_just_the_questions_and_their_options(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    typing(monkeypatch, *FOUNDER_TYPES)

    assert run_questions.main([str(BROKEN_SHOP), "--brief"]) == 0

    out = capsys.readouterr().out
    assert "Why we ask:" not in out and "Found in your code at:" not in out
    assert "\nQuestion 5 of 5\nYour app stores the four fields listed above. Code can't show" in out
    assert saved(tmp_path)["answers"] == FOUNDER_ANSWERS


def test_every_part_can_be_skipped_and_is_saved_as_unanswered(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    typing(monkeypatch, *[""] * 9)

    assert run_questions.main([str(BROKEN_SHOP)]) == 0

    assert {part["status"] for answer in saved(tmp_path)["answers"] for part in answer["parts"]} == {"unanswered"}
    assert capsys.readouterr().out.endswith("5 questions, 0 of 9 parts answered, 9 skipped.\n")


def test_what_the_founder_typed_shows_in_the_transcript_when_it_arrives_through_a_pipe(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    typing(monkeypatch, *FOUNDER_TYPES)

    run_questions.main([str(BROKEN_SHOP)])

    out = capsys.readouterr().out
    assert "Choose 1-6, or press Enter to skip: 6\n\nQuestion 2 of 5\n" in out
    assert "Where, if you know? (press Enter to skip): United States, Mixpanel's default\n" in out
    assert f"Preflight's questions about {BROKEN_SHOP}\n" in out


def test_out_chooses_where_the_state_is_saved(monkeypatch, tmp_path):
    typing(monkeypatch, *FOUNDER_TYPES)

    assert run_questions.main([str(BROKEN_SHOP), "--out", str(tmp_path / "answers.json")]) == 0

    assert saved(tmp_path, "answers.json")["answers"] == FOUNDER_ANSWERS


def test_a_repo_with_nothing_to_ask_about_is_still_saved_and_says_what_wasnt_asked(monkeypatch, tmp_path, capsys):
    repo, here = tmp_path / "notes", tmp_path / "here"
    repo.mkdir()
    here.mkdir()
    (repo / "notes.txt").write_text("Shopping list\n", encoding="utf-8")
    monkeypatch.chdir(here)

    assert run_questions.main([str(repo)]) == 0

    state = saved(here, "notes.preflight.json")
    assert (state["questions"], state["answers"]) == ([], [])
    out = capsys.readouterr().out
    assert "There are no questions to ask.\n" in out
    assert "Not asked: consent_mechanism (no_evidence: the scan found nothing in the code to cite)\n" in out
    assert "Not asked: processing_basics (no_evidence: the scan found nothing in the code to cite)\n" in out


def test_input_that_ends_before_the_questions_do_leaves_the_rest_unanswered(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    typing(monkeypatch, "6")

    assert run_questions.main([str(BROKEN_SHOP)]) == 0

    parts = [part for answer in saved(tmp_path)["answers"] for part in answer["parts"]]
    assert [part["status"] for part in parts] == ["answered"] + ["unanswered"] * 8
    assert "Input ended, so every part not answered yet is recorded as unanswered.\n" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# A console: every key is read only once its question and prompt are on the screen
# ---------------------------------------------------------------------------

class Screen(io.StringIO):
    """One of a console's output streams, as the screen gets it: text reaches the screen only when it's flushed."""

    def __init__(self):
        super().__init__()
        self.drawn = ""

    def flush(self):
        self.drawn = self.getvalue()

    def isatty(self):
        return True

    def reconfigure(self, **options):
        pass


class Keyboard(io.StringIO):
    """A console's keyboard, where the founder typed every key before the questions had finished drawing.

    Each read records what the screen showed at that moment, what was written but not yet on it, and what went down
    the console's other output stream.
    """

    def __init__(self, typed, screen, other):
        super().__init__("".join(f"{line}\n" for line in typed))
        self.screen, self.other, self.reads = screen, other, []

    def readline(self, *args):
        self.reads.append({"drawn": self.screen.drawn, "waiting": self.screen.getvalue()[len(self.screen.drawn):],
                           "other": self.other.getvalue()})
        return super().readline(*args)

    def isatty(self):
        return True

    def reconfigure(self, **options):
        pass


def console_input(prompt=""):
    """input() as CPython runs it on a console: it flushes stdout, then writes the prompt to stderr, not stdout, and
    reads a line. That's PyOS_StdioReadline in Parser/myreadline.c, in the 3.11.9 source."""
    sys.stdout.flush()
    sys.stderr.write(prompt)
    sys.stderr.flush()
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.removesuffix("\n")


def test_keys_typed_while_the_options_draw_are_read_only_once_the_options_and_prompt_are_on_screen(monkeypatch,
                                                                                                    tmp_path):
    """A key typed while a question's options are drawing must not land among them.

    input() sends the prompt to stderr and the options to stdout, so the two can reach the screen out of step with
    the keys: a "2" typed while question 3's options drew would land inside option 3, and "Choose 1-3" never appear.
    """
    screen, other = Screen(), Screen()
    keyboard = Keyboard(FOUNDER_TYPES, screen, other)
    monkeypatch.setattr(sys, "stdout", screen)
    monkeypatch.setattr(sys, "stderr", other)
    monkeypatch.setattr(sys, "stdin", keyboard)
    monkeypatch.setattr(builtins, "input", console_input)

    assert run_questions.main([str(BROKEN_SHOP), "--out", str(tmp_path / "answers.json")]) == 0

    assert len(keyboard.reads) == len(FOUNDER_TYPES)
    for read in keyboard.reads:
        assert read["waiting"] == ""  # nothing written was still on its way to the screen when a key was read
        assert "press Enter to skip" not in read["other"]  # and no prompt went down the other stream
    assert keyboard.reads[4]["drawn"].endswith(  # question 3's choice, the fifth line typed
        "  3. Should be signed-in users only, but it isn't checked yet\nChoose 1-3, or press Enter to skip: ")
    assert screen.getvalue() == screen.drawn  # the closing lines are on the screen too, not left waiting
    assert saved(tmp_path, "answers.json")["answers"] == FOUNDER_ANSWERS  # every key, for the question it was typed for


def test_stopping_with_ctrl_c_saves_nothing(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)

    def interrupted(*args, **options):
        raise KeyboardInterrupt

    monkeypatch.setattr(run_questions.terminal, "ask", interrupted)

    assert run_questions.main([str(BROKEN_SHOP)]) == 130
    assert list(tmp_path.iterdir()) == []
    assert capsys.readouterr().err == "\nrun_questions.py: stopped before the answers were saved, so nothing was written\n"


# ---------------------------------------------------------------------------
# Where the state is saved: never over earlier answers, never inside the scanned repo
#
# A path known before the scan is checked before it, so a refused run costs no scan,
# no clone and no labelling request. Only a URL's default name waits: its clone's folder names it.
# ---------------------------------------------------------------------------

def never_scanned(monkeypatch) -> None:
    monkeypatch.setattr(run_scan, "scan_target", lambda target: pytest.fail(f"{target} was scanned"))


def test_an_existing_file_is_never_overwritten_and_nothing_is_scanned(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / SAVED).write_text("earlier answers", encoding="utf-8")
    never_scanned(monkeypatch)

    with pytest.raises(SystemExit) as refused:
        run_questions.main([str(BROKEN_SHOP)])

    assert refused.value.code == 2
    assert (tmp_path / SAVED).read_text(encoding="utf-8") == "earlier answers"
    assert f"{SAVED} already exists, so nothing was asked" in capsys.readouterr().err


def test_the_state_is_never_saved_inside_the_repo_it_scanned(monkeypatch, tmp_path, capsys):
    """A later scan of the repo would read the saved answers, consent terms and all, as the repo's own code."""
    repo = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, repo)
    monkeypatch.chdir(repo)
    never_scanned(monkeypatch)

    with pytest.raises(SystemExit) as refused:
        run_questions.main(["."])

    assert refused.value.code == 2
    assert "shop.preflight.json is inside the repo being scanned, so nothing was asked" in capsys.readouterr().err
    assert not (repo / "shop.preflight.json").exists()


def test_a_folder_to_save_in_that_doesnt_exist_is_refused_before_anything_is_scanned(monkeypatch, tmp_path, capsys):
    never_scanned(monkeypatch)

    with pytest.raises(SystemExit) as refused:
        run_questions.main([str(BROKEN_SHOP), "--out", str(tmp_path / "missing" / "answers.json")])

    assert refused.value.code == 2
    assert "isn't a folder, so nothing was asked" in capsys.readouterr().err


def test_an_out_that_already_exists_is_refused_before_anything_is_scanned(monkeypatch, tmp_path, capsys):
    out = tmp_path / "answers.json"
    out.write_text("earlier answers", encoding="utf-8")
    never_scanned(monkeypatch)

    with pytest.raises(SystemExit) as refused:
        run_questions.main([str(BROKEN_SHOP), "--out", str(out)])

    assert refused.value.code == 2
    assert out.read_text(encoding="utf-8") == "earlier answers"
    assert "answers.json already exists, so nothing was asked" in capsys.readouterr().err


def test_an_out_inside_the_folder_to_scan_is_refused_before_anything_is_scanned(monkeypatch, tmp_path, capsys):
    repo = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, repo)
    never_scanned(monkeypatch)

    with pytest.raises(SystemExit) as refused:
        run_questions.main([str(repo), "--out", str(repo / "answers.json")])

    assert refused.value.code == 2
    assert "is inside the repo being scanned, so nothing was asked" in capsys.readouterr().err


def test_an_out_for_a_url_is_checked_before_anything_is_cloned(monkeypatch, tmp_path, capsys):
    out = tmp_path / "answers.json"
    out.write_text("earlier answers", encoding="utf-8")
    monkeypatch.setattr(run_scan, "clone_repo", lambda url: pytest.fail(f"{url} was cloned"))

    with pytest.raises(SystemExit) as refused:
        run_questions.main([URL, "--out", str(out)])

    assert refused.value.code == 2
    assert out.read_text(encoding="utf-8") == "earlier answers"
    assert "answers.json already exists, so nothing was asked" in capsys.readouterr().err


def test_a_url_s_default_name_is_checked_once_its_clone_names_it_and_before_any_question(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / SAVED).write_text("earlier answers", encoding="utf-8")
    cloned = []
    monkeypatch.setattr(run_scan, "clone_repo", lambda url: cloned.append(url) or (BROKEN_SHOP, COMMIT))
    no_question_asked(monkeypatch)

    with pytest.raises(SystemExit) as refused:
        run_questions.main([URL])

    assert refused.value.code == 2
    assert cloned == [URL]
    assert (tmp_path / SAVED).read_text(encoding="utf-8") == "earlier answers"
    assert f"{SAVED} already exists, so nothing was asked" in capsys.readouterr().err


def another_run_saves_while_the_founder_answers(monkeypatch, *paths: Path) -> None:
    """Another run of the same command writes its state at each path while this founder is still answering."""
    ask = run_questions.terminal.ask

    def answering(*args, **options):
        answers = ask(*args, **options)
        for path in paths:
            path.write_text("another run's answers", encoding="utf-8")
        return answers

    monkeypatch.setattr(run_questions.terminal, "ask", answering)


def test_a_file_that_appears_while_the_founder_answers_is_left_alone_and_the_state_saved_beside_it(monkeypatch, tmp_path,
                                                                                                   capsys):
    """Found in review: the file was checked before the questions and written after them, so a second run
    saving to the same name meanwhile would have been written over. Every file is now created exclusively, and this
    run's answers are kept too."""
    monkeypatch.chdir(tmp_path)
    typing(monkeypatch, *FOUNDER_TYPES)
    another_run_saves_while_the_founder_answers(monkeypatch, tmp_path / SAVED)

    assert run_questions.main([str(BROKEN_SHOP)]) == 0

    assert (tmp_path / SAVED).read_text(encoding="utf-8") == "another run's answers"
    assert saved(tmp_path, "broken_shop.preflight-2.json")["answers"] == FOUNDER_ANSWERS
    out = capsys.readouterr().out
    assert (f"{SAVED} appeared while you were answering, so it was left alone and the state was saved beside it.\n"
            in out)
    assert out.endswith("\nSaved to broken_shop.preflight-2.json: 5 questions, 8 of 9 parts answered, 1 skipped.\n")


def test_the_state_is_saved_at_the_first_free_name_beside_it(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    typing(monkeypatch, *FOUNDER_TYPES)
    another_run_saves_while_the_founder_answers(monkeypatch, tmp_path / SAVED, tmp_path / "broken_shop.preflight-2.json")

    assert run_questions.main([str(BROKEN_SHOP)]) == 0

    assert (tmp_path / "broken_shop.preflight-2.json").read_text(encoding="utf-8") == "another run's answers"
    assert saved(tmp_path, "broken_shop.preflight-3.json")["answers"] == FOUNDER_ANSWERS


# ---------------------------------------------------------------------------
# A URL: run_scan.py's rules, through run_scan.py's own function
# ---------------------------------------------------------------------------

def test_a_url_is_scanned_through_run_scan_s_own_function_with_the_clone_s_commit(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_scan, "clone_repo", lambda url: (BROKEN_SHOP, COMMIT) if url == URL else pytest.fail(url))
    typing(monkeypatch, *FOUNDER_TYPES)

    assert run_questions.main([URL]) == 0

    assert saved(tmp_path)["repo"]["commit_sha"] == COMMIT


@pytest.mark.parametrize("target", ["ext::sh -c touch% pwned", "git@github.com:o/r.git", "http://github.com/o/r"])
def test_a_url_run_scan_wont_clone_is_refused_the_same_way_before_anything_runs(target, monkeypatch, capsys):
    monkeypatch.setattr(agent, "scan_repo", lambda path: pytest.fail(f"{path} was scanned"))

    with pytest.raises(SystemExit) as refused:
        run_questions.main([target])

    assert refused.value.code == 2
    assert "isn't an https:// URL, so nothing was cloned" in capsys.readouterr().err


def test_a_path_that_isnt_a_local_folder_is_refused(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as refused:
        run_questions.main(["missing"])

    assert refused.value.code == 2
    assert "missing isn't a local folder or an https:// URL" in capsys.readouterr().err


def test_a_failed_clone_ends_the_run_before_any_question(monkeypatch, capsys):
    def fails(url):
        raise run_scan.CloneFailed("couldn't clone https://github.com/o/r: fatal: repository not found")

    monkeypatch.setattr(run_scan, "clone_repo", fails)
    no_question_asked(monkeypatch)

    assert run_questions.main(["https://github.com/o/r"]) == 1
    assert capsys.readouterr().err == (
        "run_questions.py: error: couldn't clone https://github.com/o/r: fatal: repository not found\n")


NETWORK_AND_PROCESS_MODULES = {"subprocess", "socket", "ssl", "urllib", "http", "httpx", "requests", "ftplib",
                               "smtplib", "xmlrpc", "multiprocessing", "asyncio", "webbrowser", "pty", "git", "pygit2",
                               "dulwich", "shutil", "tempfile"}


def test_run_questions_has_no_git_or_network_code_of_its_own():
    """No second path to git: it clones only through run_scan.scan_target."""
    imported = set()
    for node in ast.walk(ast.parse(RUN_QUESTIONS.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    assert imported & NETWORK_AND_PROCESS_MODULES == set()
    assert "run_scan" in imported


# ---------------------------------------------------------------------------
# As a founder runs it: a fresh Python, on a console that isn't UTF-8
# ---------------------------------------------------------------------------

def run_cli(*args: str, typed: list[str] | bytes, **env: str) -> tuple[int, str, str]:
    """run_questions.py in a fresh Python, as a person runs it, with no OpenAI key in its environment.

    typed is the founder's lines, or the exact bytes a shell's pipe sends.
    """
    environment = {name: value for name, value in os.environ.items() if name != "OPENAI_API_KEY"} | env
    piped = typed if isinstance(typed, bytes) else "".join(f"{line}\n" for line in typed).encode()
    run = subprocess.run([sys.executable, str(RUN_QUESTIONS), *args], input=piped, env=environment, capture_output=True,
                         timeout=120)
    return (run.returncode, *(stream.decode("utf-8").replace("\r\n", "\n") for stream in (run.stdout, run.stderr)))


def test_arabic_typed_and_arabic_saved_survive_a_console_that_isnt_utf8(tmp_path):
    typed = [PURPOSE_IN_ARABIC if line.startswith("Creating customer accounts") else line for line in FOUNDER_TYPES]

    code, out, err = run_cli(str(BROKEN_SHOP), "--out", str(tmp_path / "answers.json"), typed=typed,
                             PYTHONIOENCODING="cp1252")

    assert code == 0, err
    state = saved(tmp_path, "answers.json")
    assert state["answers"][4]["parts"][0]["text"] == PURPOSE_IN_ARABIC  # read as UTF-8, whatever the console's page
    assert f"Your answer (press Enter to skip): {PURPOSE_IN_ARABIC}\n" in out  # and written back as itself
    raw = (tmp_path / "answers.json").read_text(encoding="utf-8")
    assert all(term in raw for term in keywords.CONSENT_TERMS)  # searched_for's Arabic saved as itself, not escaped


def test_a_byte_order_mark_from_powershell_s_pipe_isnt_read_as_part_of_the_first_answer(tmp_path):
    """PowerShell 5.1 starts what it pipes with a UTF-8 byte-order mark and ends each line with CRLF. Read into the
    first answer, the mark would make "6" an invalid choice, and every answer after it would be recorded one part
    early."""
    piped = codecs.BOM_UTF8 + "".join(f"{line}\r\n" for line in FOUNDER_TYPES).encode("utf-8")

    code, out, err = run_cli(str(BROKEN_SHOP), "--out", str(tmp_path / "answers.json"), typed=piped,
                             PYTHONIOENCODING="cp1252")

    assert code == 0, err
    assert saved(tmp_path, "answers.json")["answers"] == FOUNDER_ANSWERS
    assert "Choose 1-6, or press Enter to skip: 6\n" in out


def test_the_log_goes_to_stderr_and_the_questions_to_stdout(tmp_path):
    code, out, err = run_cli(str(CLEAN_SHOP_JS), "--out", str(tmp_path / "answers.json"), typed=[""] * 4,
                             PYTHONIOENCODING="utf-8")

    assert code == 0, err
    assert err == ("INFO scanner.interpret: nothing to label: no personal data fields, SDKs or storage hints, so OpenAI "
                   "wasn't called\n")
    assert "Question 1 of 2\n" in out and "Question 2 of 2\n" in out
