"""One check per job, run on a background thread through the pipeline's own entry points.

What a job is doing is what its agent is doing: the step is set as each agent's entry point is entered, never from a
timer. Two sub-steps come from the agents' own log lines, read by Progress: the Reader's
clone finishing, and the Judge deciding its points one by one.

A check has two halves, with the founder in between. ``Jobs.start`` clones and scans the repo and picks Agent 2's
questions; ``Jobs.answer`` records the answers and runs Agents 3, 4 and 5, the same three calls in the same order as
run_report.run_pipeline. Each half is one turn through the pipeline, and jobs take turns. That is not caution for its own
sake. scan_repo builds scan_status.skipped from a handler it puts on the process-wide "scanner" logger for the length
of one scan, so two scans at once in one process would each record the other's skipped files; and Agent 3 keeps one
query cache file. Waiting for answers is not a turn, so a founder answering holds nobody up, and a job waiting its turn
says so.

A failure costs the job its current step and never the state before it. After the answers, "try again" runs only the
stages the state lacks, from the last state an agent wrote, as run_report.py --from-state does. Before them, the page
starts a new check, because the founder has given nothing that would be lost.

Jobs live in memory, and a restarted server has none. The clone is removed by scan_target itself as soon as its scan is
over, finished or not, so nothing of a repo outlives the Reader's step: the state
records the commit instead.
"""

import logging
import os
import re
import secrets
import shutil
import threading
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

import run_scan  # first: it imports scanner.agent, whose guard turns LangSmith tracing off before LangChain loads (C3)
import run_report
from advise.agent import ADVISOR_KEYS, UNJUDGED, run_advisor
from clarify.agent import NOT_RUN, generate_questions, process_answers
from judge.agent import JUDGE_KEYS, run_judge
from scanner import interpret
from scanner.agent import _tracing_v2_is_enabled

from web import uploads, views
from web import wording as w

logger = logging.getLogger(__name__)

QUEUED, RUNNING, AWAITING_ANSWERS, DONE, FAILED = "queued", "running", "awaiting_answers", "done", "failed"

# Where a check's code came from: a public repo's link; an uploaded .zip of a private one; or, with run_web.py's
# developer switch on, a folder on this machine, scanned the way the command lines scan one.
LINK, UPLOAD, FOLDER = "link", "upload", "folder"

# The key the saved state records an uploaded archive under, since it has no commit.
# It is the web layer's own key, written once after the scan and never by an agent: {"file_name", "sha256"}.
UPLOAD_KEY = "upload"

# Agents 3, 4 and 5 in pipeline order: the step, the key that says it has already run, and its entry point, looked up
# when it runs. Agent 3 goes through run_report.researcher, which imports its stack only when it runs (C4') and turns
# its failure into a reason a founder can act on.
AFTER_THE_ANSWERS = (
    (w.RESEARCHER, "legal_points", lambda state: run_report.researcher(state)),
    (w.JUDGE, "findings", lambda state: run_judge(state)),
    (w.ADVISOR, "action_plan", lambda state: run_advisor(state)),
)

# run_scan's refusals end their first sentence here; what follows is advice for the command line.
CLONED_NOTHING = "so nothing was cloned"
# git's own words for a repository that isn't there or isn't public. GitHub answers both by asking for a login, which
# is switched off, so run_scan's message then carries "terminal prompts disabled"; other hosts say "not found" or 404.
NOT_THERE = re.compile(r"not found|terminal prompts disabled|returned error: 40[134]", re.IGNORECASE)


class NotWaiting(RuntimeError):
    """The job isn't in the state the request needs, such as answers sent twice."""


# ---------------------------------------------------------------------------
# A job
# ---------------------------------------------------------------------------

class Job:
    """One check: where it is, what it asks, what it found, or why it stopped.

    The page reads a job while its thread writes it, so every read and write takes the job's lock.
    """

    def __init__(self, target: str, source: str = LINK):
        self.id = secrets.token_urlsafe(16)
        self.target, self.source = target, source
        if source == LINK:
            self.name = run_scan._folder_name(target)
        elif source == UPLOAD:
            self.name = uploads._folder_name(target) or "upload"
        else:
            self.name = Path(target).expanduser().resolve().name
        self.lock = threading.Lock()
        self.status, self.stage, self.detail = QUEUED, w.READER, w.QUEUED
        self.progress: dict | None = None
        self.state: dict | None = None          # the last state an agent wrote that this job kept
        self.questions: list | None = None
        self.report: dict | None = None
        self.error: dict | None = None
        self._decided: set[str] = set()
        self.spent: str | None = None           # no credit, or the spend limit, named in this attempt's log lines

    def update(self, **changes) -> None:
        with self.lock:
            for name, value in changes.items():
                setattr(self, name, value)

    def step(self, stage: str, detail: str | None = None) -> None:
        """The agent this job is now running, set as its entry point is entered."""
        self.update(status=RUNNING, stage=stage, detail=detail or w.STEP_DETAILS[stage], progress=None)

    def judging(self, total: int) -> None:
        with self.lock:
            self._decided = set()
            self.progress = _progress(0, total)

    def decided(self, point: str) -> None:
        """One more of the Judge's points decided, whatever the outcome."""
        with self.lock:
            if self.progress is None:
                return
            self._decided.add(point)
            total = self.progress["total"]
            self.progress = _progress(min(len(self._decided), total), total)

    def fail(self, kind: str, retry: str | None, message: str | None = None, **words) -> None:
        """Stop here, saying what happened in words a founder can act on, and what "try again" would do. The AI
        service failing because the OpenAI account has no credit left, or its project has reached its spending
        limit, is said as that."""
        with self.lock:
            if kind == w.AI_UNAVAILABLE and self.spent:
                kind = self.spent
            said = message or MESSAGES[kind].format(step=w.STEP_IN_A_SENTENCE[self.stage], doing=w.DOING[self.stage],
                                                    **words)
            self.status, self.detail, self.progress = FAILED, "", None
            self.error = {"kind": kind, "stage": self.stage, "title": w.TITLES[kind], "message": said, "retry": retry}

    def view(self) -> dict:
        """What the page reads: never the state itself, which the page downloads on its own."""
        with self.lock:
            repo = (self.state or {}).get("repo") or {}
            return {
                "id": self.id,
                "repo": {"source": self.source, "url": run_scan.shown(self.target) if self.source == LINK else None,
                         "name": self.name, "commit": repo.get("commit_sha"),
                         "upload": (self.state or {}).get(UPLOAD_KEY)},
                "status": self.status,
                "stage": self.stage,
                "step": w.STEPS.index(self.stage),
                "steps": [{"key": step, "name": w.STEP_NAMES[step], "detail": w.STEP_DETAILS[step]}
                          for step in w.STEPS],
                "detail": self.detail,
                "progress": self.progress,
                "questions": self.questions if self.status == AWAITING_ANSWERS else None,
                "report": self.report if self.status == DONE else None,
                "error": self.error,
            }


MESSAGES = {
    w.BAD_LINK: w.BAD_LINK_MESSAGE,
    w.NOT_FOUND: w.NOT_FOUND_MESSAGE,
    w.CLONE_FAILED: w.CLONE_FAILED_MESSAGE,
    w.AI_UNAVAILABLE: w.AI_UNAVAILABLE_MESSAGE,
    w.NO_CREDIT: w.NO_CREDIT_MESSAGE,
    w.SPEND_LIMIT: w.SPEND_LIMIT_MESSAGE,
    w.UNREADABLE: w.UNREADABLE_MESSAGE,
    w.INTERNAL: w.INTERNAL_MESSAGE,
}


def _progress(done: int, total: int) -> dict:
    return {"done": done, "total": total, "line": w.POINTS_DECIDED.format(done=done, total=total)}


# ---------------------------------------------------------------------------
# The jobs
# ---------------------------------------------------------------------------

class Jobs:
    """Every check this server holds, and the one pipeline they take turns through.

    ``background`` runs a half of a check; by default on a thread of its own. The tests pass one that runs it at once.
    ``allow_folders`` is run_web.py's developer switch, off unless it is given.
    """

    def __init__(self, background: Callable[[Callable[[], None]], None] | None = None, allow_folders: bool = False):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._turns = threading.Lock()
        self._background = background or _on_a_thread
        self.allow_folders = allow_folders
        self.progress = Progress()
        self.progress.attach()

    def close(self) -> None:
        self.progress.detach()

    def start(self, target: str) -> Job:
        """Clone, scan and pick the questions for a link run_scan.check_url has accepted. A folder on this machine is
        scanned only with the developer switch on, and then as the command lines scan one: in place, never removed."""
        if run_scan.looks_like_url(target):
            source = LINK
        elif self.allow_folders and Path(target).expanduser().is_dir():
            source = FOLDER
        else:
            raise ValueError("only a repository's link is scanned from the web; a folder only with the developer switch")
        job = Job(target, source)
        with self._lock:
            self._jobs[job.id] = job
        self._background(lambda: self._run(job, self._scan))
        return job

    def start_upload(self, upload: uploads.Upload) -> Job:
        """Unpack an archive the server has received and checked, scan it as a folder and pick the questions, on a
        thread of its own. Its folder is deleted as soon as the scan is over, finished or not, as a clone's is."""
        job = Job(upload.name, UPLOAD)
        with self._lock:
            self._jobs[job.id] = job
        self._background(lambda: self._run(job, lambda started: self._scan_upload(started, upload)))
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def answer(self, job: Job, answers: dict) -> None:
        """Record the founder's answers now, then run Agents 3, 4 and 5 in the background.

        Raises NotWaiting unless the job is waiting for answers, so answers sent twice are refused, and ValueError, from
        process_answers itself, when they don't fit the questions; either way nothing changes.
        """
        with job.lock:
            if job.status != AWAITING_ANSWERS:
                raise NotWaiting("waiting for answers")
            answered = process_answers(job.state, answers)
            job.state, job.status, job.stage, job.detail = answered, QUEUED, w.RESEARCHER, w.QUEUED
        self._background(lambda: self._run(job, self._check))

    def retry(self, job: Job) -> None:
        """Try again after the answers, which are never asked again. Raises NotWaiting for anything else.

        A check that failed runs the stages its state lacks, from the last state an agent wrote. A finished report
        with any point not judged is judged afresh: from the state as it was
        before the Judge ran, Agents 4 and 5 run again, and nothing is patched into the report they wrote before.
        """
        with job.lock:
            failed = job.status == FAILED and (job.error or {}).get("retry") == w.RESUME
            unjudged = job.status == DONE and bool((job.report or {}).get("not_judged"))
            if not (failed or unjudged):
                raise NotWaiting("waiting to be tried again")
            if unjudged:
                job.state, job.report = before_the_judge(job.state), None
            job.status, job.detail, job.error = QUEUED, w.QUEUED, None
        self._background(lambda: self._run(job, self._check))

    # -- the two halves -----------------------------------------------------------------------------------------

    def _run(self, job: Job, half: Callable[[Job], None]) -> None:
        """One half of a check, in its turn. Until its turn comes the job says it is queued, as every way in leaves it,
        and its first step says it is running. A job that stops unexpectedly says so, and never sits "running"."""
        try:
            with self._turns, self.progress.following(job):
                job.update(spent=None)          # what a try again is told is what this attempt saw
                half(job)
        except Exception as error:  # noqa: BLE001 - reported on the page, and in full in the server's log
            logger.exception("the check of %s stopped while %s was %s", run_scan.shown(job.target),
                             w.STEP_IN_A_SENTENCE[job.stage], w.DOING[job.stage])
            answered = job.state is not None and "answers" in job.state
            job.fail(w.INTERNAL, retry=w.RESUME if answered else w.RESCAN, error=type(error).__name__)

    def _scan(self, job: Job) -> None:
        """The Reader and the Interviewer's questions: scan_target clones, scans and removes the clone, or scans a
        folder in place."""
        job.step(w.READER, w.CLONING if job.source == LINK else w.STEP_DETAILS[w.READER])
        try:
            state = run_scan.scan_target(job.target)
        except (run_scan.UnsafeUrl, run_scan.NotAFolder) as refused:
            return job.fail(w.BAD_LINK, retry=None, reason=first_sentence(refused))
        except run_scan.CloneFailed as failed:
            if NOT_THERE.search(str(failed)):
                return job.fail(w.NOT_FOUND, retry=None)
            return job.fail(w.CLONE_FAILED, retry=w.RESCAN, reason=_capitalised(run_scan.shown(str(failed))))
        self._after_the_scan(job, state)

    def _scan_upload(self, job: Job, upload: uploads.Upload) -> None:
        """The Reader, on an uploaded archive: unpacked, scanned in place as a folder is, and deleted once the scan is
        over, finished or not. The state records the archive's name and hash, since there is no commit."""
        try:
            job.step(w.READER, w.UNPACKING)
            try:
                folder = uploads.unpack(upload)
            except uploads.Refused as refused:
                return job.fail(refused.kind, retry=None, message=refused.message)
            job.step(w.READER)
            state = run_scan.scan_target(str(folder))
        finally:
            uploads.discard(upload)
        state[UPLOAD_KEY] = upload.record()
        self._after_the_scan(job, state)

    def _after_the_scan(self, job: Job, state: dict) -> None:
        """What the Reader wrote, checked before a question is asked, then the Interviewer's questions."""
        job.update(state=state)
        tools = state["scan_status"]["tools"]
        if tools.get("collect_files") == "failed":
            return job.fail(w.UNREADABLE, retry=None)
        if tools.get("interpret") == "failed":
            # Every label is empty, and the Judge rates Sensitive Data from them, so a report built on this scan would
            # understate it. The founder has answered nothing yet, so stopping here costs them nothing.
            return job.fail(w.AI_UNAVAILABLE, retry=w.RESCAN)

        job.step(w.INTERVIEWER, w.CHOOSING)
        asked = generate_questions(state)
        if NOT_RUN in asked["question_status"].values():
            return job.fail(w.SERVER_SETUP, retry=None, message=w.TRACING_ON)
        job.update(state=asked, questions=views.questions(asked), status=AWAITING_ANSWERS, detail="")

    def _check(self, job: Job) -> None:
        """The Researcher, the Judge and the Advisor, each skipped when the state already holds what it writes."""
        state = job.state
        for stage, key, run in AFTER_THE_ANSWERS:
            if key in state:
                continue
            job.step(stage)
            if stage == w.JUDGE:
                job.judging(len(state["legal_points"]) + len(state.get("legal_unmatched") or []))
            try:
                written = run(state)
            except run_report.StageFailed as failed:
                return job.fail(retry=w.RESUME, **_why_agent_3_stopped(failed))
            if stage == w.JUDGE and (stopped := _nothing_judged(written)):
                # Kept out of the state, so "try again" judges again from Agent 3's.
                return job.fail(retry=w.RESUME, **stopped)
            state = written
            job.update(state=state)
        # Points the Judge could not pay for are named as that on the page, not left to the log.
        job.update(report=views.report(state, spent=job.spent), status=DONE, detail="", progress=None)


def before_the_judge(state: dict) -> dict:
    """The state as it was before the Judge ran: Agents 1 to 3's output and the founder's answers. The state is
    append-only, and Agents 4 and 5 only add their own keys, so taking those away gives back exactly what they were
    handed."""
    return {key: value for key, value in state.items() if key not in JUDGE_KEYS + ADVISOR_KEYS}


def _on_a_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, daemon=True, name="preflight-check").start()


def _why_agent_3_stopped(failed: run_report.StageFailed) -> dict:
    """What stopped Agent 3, from the exception run_report.researcher raised it from."""
    cause = failed.__cause__ or failed.__context__
    try:
        from rag.embeddings import (EmbeddingError, ModelUnavailable, NoCredit,  # loaded already: Agent 3 just ran
                                    SpendLimitReached)
    except ImportError:
        return {"kind": w.SERVER_SETUP, "message": run_scan.shown(str(failed))}
    if isinstance(cause, SpendLimitReached):
        return {"kind": w.SPEND_LIMIT}
    if isinstance(cause, NoCredit):
        return {"kind": w.NO_CREDIT}
    if isinstance(cause, EmbeddingError):
        return {"kind": w.AI_UNAVAILABLE}
    if isinstance(cause, (ModelUnavailable, FileNotFoundError, ImportError)):
        return {"kind": w.SERVER_SETUP, "message": run_scan.shown(str(failed))}
    return {"kind": w.INTERNAL, "error": type(cause or failed).__name__}


def _nothing_judged(state: dict) -> dict | None:
    """Why no point at all was judged, or None when at least one was. A few points that failed are named in the report
    instead, as run_report.py names them; a Judge that decided nothing has no report to give."""
    statuses = list(state["judge_status"]["points"].values())
    if not statuses or any(status not in UNJUDGED for status in statuses):
        return None
    if all(status == NOT_RUN for status in statuses):
        return {"kind": w.SERVER_SETUP, "message": w.TRACING_ON}
    return {"kind": w.AI_UNAVAILABLE}


def first_sentence(refused: Exception) -> str:
    """run_scan's reason for refusing a link, up to "so nothing was cloned": what follows is advice for the command
    line, such as cloning a private repo yourself and passing its folder, which the web doesn't take."""
    said = str(refused)
    end = said.find(CLONED_NOTHING)
    return said[:end + len(CLONED_NOTHING)] + "." if end >= 0 else said


def _capitalised(text: str) -> str:
    return text[:1].upper() + text[1:]


# ---------------------------------------------------------------------------
# What stops this server running a check at all
# ---------------------------------------------------------------------------

def problems() -> list[str]:
    """Each thing that would stop a check, found before a founder spends time on the questions. [] when ready."""
    found = []
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        found.append(w.NO_KEY)
    if _tracing_v2_is_enabled():
        found.append(w.TRACING_ON)
    if shutil.which("git") is None:
        found.append(w.NO_GIT)
    found += _agent_3_problems()
    return found


def _agent_3_problems() -> list[str]:
    """Whether Agent 3 can run: its packages, and its index on disk, read through Agent 3's own naming. Agent 3's stack
    is imported here and when Agent 3 runs, and nowhere else (C4')."""
    try:
        from rag import store
    except ImportError:
        return [w.NO_AGENT_3]
    vectors, metadata, _ = store.index_paths(store.index_name())
    return [] if vectors.is_file() and metadata.is_file() else [w.NO_INDEX]


# ---------------------------------------------------------------------------
# Progress: the sub-steps, from the agents' own log lines
# ---------------------------------------------------------------------------

# run_scan's line when a clone has finished, and the scan of the clone begins.
CLONED = ("run_scan", "cloned %s at commit")
# The Judge's lines that each mean one point is decided, and which argument names the point: the gate's reply, a gate
# call that failed, and a point that arrived with nothing to judge. A re-search names a point already counted.
DECIDED = (
    ("judge.gate", "reply from %s for %s", 1),
    ("judge.agent", "judging %s failed", 0),
    ("judge.agent", "%s arrived with no article at all", 0),
    ("judge.agent", "%s is in legal_unmatched but this state no longer builds it", 0),
)


# The sentences an agent logs when the OpenAI account can't pay for a request, and the kind each is on the page.
SPENT = ((interpret.NO_CREDIT, w.NO_CREDIT), (interpret.SPEND_LIMIT, w.SPEND_LIMIT))


class Progress(logging.Handler):
    """The two sub-steps a step alone doesn't show, read from the agents' own INFO lines, and why OpenAI stopped
    answering, read from the line an agent logs when the account has no credit left or its project has reached its
    spending limit.

    Each line goes to the job whose thread wrote it; a line no job wrote is ignored. It reads a line and never raises into
    the agent that logged it: a progress line must cost a check nothing.
    """

    LOGGERS = ("run_scan", "judge", "scanner")

    def __init__(self):
        super().__init__(logging.INFO)
        self._following: dict[int, Job] = {}
        self._levels: dict[str, int] = {}

    def attach(self) -> None:
        """Listen. The lines are INFO lines, so a logger set quieter is lowered to INFO while attached."""
        for name in self.LOGGERS:
            named = logging.getLogger(name)
            self._levels[name] = named.level
            if named.getEffectiveLevel() > logging.INFO:
                named.setLevel(logging.INFO)
            named.addHandler(self)

    def detach(self) -> None:
        for name, level in self._levels.items():
            named = logging.getLogger(name)
            named.removeHandler(self)
            named.setLevel(level)
        self._levels = {}

    @contextmanager
    def following(self, job: Job):
        """Send what this thread logs to this job, for as long as the block runs."""
        ident = threading.get_ident()
        self._following[ident] = job
        try:
            yield
        finally:
            self._following.pop(ident, None)

    def emit(self, record: logging.LogRecord) -> None:
        job = self._following.get(record.thread)
        if job is None:
            return
        try:
            said = str(record.msg)
            if record.name == CLONED[0] and said.startswith(CLONED[1]):
                job.update(detail=w.STEP_DETAILS[w.READER])
            for name, opening, argument in DECIDED:
                if record.name == name and said.startswith(opening):
                    job.decided(str(record.args[argument]))
            if record.levelno >= logging.ERROR:
                message = record.getMessage()
                for sentence, kind in SPENT:
                    if sentence in message:
                        job.update(spent=kind)
        except Exception:  # noqa: BLE001 - see the class's docstring
            pass
