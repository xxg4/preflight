"""The API and the page, answering requests made to this machine only.

    GET  /                         the page: static/index.html, with app.css, app.js, theme.js and the logos
    POST /api/scan                 {"url": ...}: check the link with run_scan's own rules, then start a check
    POST /api/upload?name=         a private repo's .zip as the body (application/zip): checked, then a check starts
    GET  /api/jobs/{id}            where the check is, its questions once asked, its report once done, or its error
    POST /api/jobs/{id}/answers    {"answers": {question: {part: {"choice", "text"}}}}: record them, then Agents 3-5
    POST /api/jobs/{id}/retry      after a failure past the answers, run the stages the state lacks; after a report
                                   with a point not judged, judge again from the state before the Judge ran
    GET  /api/jobs/{id}/state      the whole state so far, as the JSON file the command lines save
    GET  /api/health               whether this server can run a check at all, and if not, why

Three things keep it local, beside run_web.py binding it to 127.0.0.1. A request must name this machine as its host, so
a web page elsewhere can't reach it by pointing a domain name at 127.0.0.1. A request body is read as JSON only when it
says it is JSON (FastAPI's strict content type, on by default), and no cross-origin request is allowed, so a page on
another site can't start a check, which would spend this machine's OpenAI credit. And the OpenAI key never leaves the
process: no response carries it, and every error the page reads is the server's own words or a message already masked.

The page is served with a content security policy that lets it run only its own script and style, and load fonts
from the app alone: it makes no request beyond this machine. What a scanned repo contains reaches the page as text,
and app.js only ever inserts text, so a field name or a route written to look like markup stays text.

run_web.py's developer switch lets the link box also take a folder on this machine,
scanned as the command lines scan one. Off, the server takes public https links only, and says nothing of folders.
"""

import json
import mimetypes
from pathlib import Path

import run_scan  # first: it imports scanner.agent, whose guard turns LangSmith tracing off before LangChain loads (C3)
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect

from web import jobs as checks
from web import uploads
from web import wording as w

LOCAL_HOSTS = ["127.0.0.1", "localhost"]
STATIC = Path(__file__).resolve().parent / "static"
ZIP_TYPE = "application/zip"

# Python's own table doesn't know a web font on every system (this machine's Windows answers with nothing), and a page
# served with nosniff should get its fonts typed as fonts.
mimetypes.add_type("font/woff2", ".woff2")

# The page runs its own script and style only, loads its fonts from the app itself (static/fonts/README.md), and may
# be framed by nothing: nothing it asks for leaves this machine. Inline script and inline style are refused, so markup
# smuggled in through a scanned repo could not run.
CONTENT_SECURITY_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; "
                           "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
                           "frame-ancestors 'none'")


class ScanRequest(BaseModel):
    url: str = Field(max_length=2000)


class AnswersRequest(BaseModel):
    answers: dict  # its shape is process_answers' to check, which names the place that doesn't fit


def create_app(jobs: checks.Jobs | None = None) -> FastAPI:
    """The app, holding its jobs in memory. The tests pass Jobs that run a check at once, rather than on a thread."""
    app = FastAPI(title="Preflight", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    app.add_middleware(SecurityHeaders)
    app.state.jobs = jobs if jobs is not None else checks.Jobs()

    @app.get("/api/health")
    def health() -> dict:
        problems = checks.problems()
        return {"ready": not problems, "problems": problems, "folders": app.state.jobs.allow_folders}

    @app.post("/api/scan", status_code=201)
    def scan(request: ScanRequest):
        problems = checks.problems()
        if problems:
            return _error(503, w.SERVER_SETUP, " ".join(problems))
        target = request.url.strip()
        if app.state.jobs.allow_folders and not run_scan.looks_like_url(target):
            if not Path(target).expanduser().is_dir():
                return _error(400, w.BAD_LINK, w.NOT_A_FOLDER_MESSAGE)
            return app.state.jobs.start(target).view()
        try:
            run_scan.check_url(target)
        except run_scan.UnsafeUrl as refused:
            return _error(400, w.BAD_LINK, w.BAD_LINK_MESSAGE.format(reason=checks.first_sentence(refused)))
        return app.state.jobs.start(target).view()

    @app.post("/api/upload", status_code=201)
    async def upload(request: Request, name: str = ""):
        """A private repo's .zip, sent as the request's own body with the type application/zip and the file's name in
        ?name=. A form on another site can't send that type, and a script on one would have to ask first, and is
        refused. The body is read in chunks and stopped at 200 MB; the archive is checked before a job starts, and
        unpacked by the job, which deletes it once its scan is over."""
        problems = await run_in_threadpool(checks.problems)
        if problems:
            return _error(503, w.SERVER_SETUP, " ".join(problems))
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != ZIP_TYPE:
            return _error(415, w.NOT_A_ZIP, w.NOT_A_ZIP_MESSAGE)
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > uploads.MAX_UPLOAD_BYTES:
            return _error(413, w.TOO_LARGE, w.UPLOAD_TOO_LARGE_MESSAGE)
        try:
            # Masked once, here, before anything is named after it: the job, the folder it unpacks into, the record.
            received = await uploads.receive(request.stream(), uploads.name_of(run_scan.shown(name)))
        except uploads.Refused as refused:
            return _refused(refused)
        except ClientDisconnect:
            return Response(status_code=400)
        try:
            await run_in_threadpool(uploads.check, received)
            return app.state.jobs.start_upload(received).view()
        except uploads.Refused as refused:
            uploads.discard(received)
            return _refused(refused)
        except BaseException:
            uploads.discard(received)
            raise

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str):
        found = app.state.jobs.get(job_id)
        return found.view() if found else _no_such_check()

    @app.post("/api/jobs/{job_id}/answers", status_code=202)
    def answers(job_id: str, request: AnswersRequest):
        found = app.state.jobs.get(job_id)
        if found is None:
            return _no_such_check()
        try:
            app.state.jobs.answer(found, request.answers)
        except checks.NotWaiting as waiting:
            return _error(409, w.NOT_WAITING, w.NOT_WAITING_MESSAGE.format(waiting_for=waiting))
        except ValueError as unfit:                      # process_answers names the place, never the value
            return _error(400, w.BAD_ANSWERS, str(unfit))
        return found.view()

    @app.post("/api/jobs/{job_id}/retry", status_code=202)
    def retry(job_id: str):
        found = app.state.jobs.get(job_id)
        if found is None:
            return _no_such_check()
        try:
            app.state.jobs.retry(found)
        except checks.NotWaiting as waiting:
            return _error(409, w.NOT_WAITING, w.NOT_WAITING_MESSAGE.format(waiting_for=waiting))
        return found.view()

    @app.get("/api/jobs/{job_id}/state")
    def state(job_id: str):
        """The whole state so far, saved the way run_questions.py saves it: the record every report regenerates from."""
        found = app.state.jobs.get(job_id)
        if found is None:
            return _no_such_check()
        with found.lock:
            saved = found.state
        if saved is None:
            return _error(409, w.NOT_WAITING, w.NO_STATE_YET)
        return Response(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{found.name}.preflight.json"'})

    # Last, so every /api route above answers first: the page and its files, with / serving index.html.
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="page")
    return app


class SecurityHeaders:
    """The headers every response carries: the page's content security policy, no sniffing, no referrer, no framing,
    and no caching of what the API says, which holds a founder's answers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        api = scope["path"].startswith("/api/")

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Frame-Options"] = "DENY"
                headers["Cache-Control"] = "no-store" if api else "no-cache"
            await send(message)

        await self.app(scope, receive, with_headers)


def _error(status: int, kind: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"kind": kind, "title": w.TITLES[kind], "message": message, "retry": None}},
                        status_code=status)


def _no_such_check() -> JSONResponse:
    return _error(404, w.NO_SUCH_CHECK, w.NO_SUCH_CHECK_MESSAGE)


def _refused(refused: "uploads.Refused") -> JSONResponse:
    return _error(413 if refused.kind == w.TOO_LARGE else 400, refused.kind, refused.message)
