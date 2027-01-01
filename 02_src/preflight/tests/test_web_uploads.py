"""web/uploads.py and POST /api/upload: a private repo's .zip, received, checked, unpacked, scanned and deleted.

Every archive here is built in the test, in memory, and nothing reaches the network or a model. The temp folder is
moved to the test's own, so "nothing is left behind" is a directory listing. The checks run offline through the same
TestClient as the other web tests, one check at a time in the test's own thread.
"""

import hashlib
import io
import json
import stat
import tempfile
import warnings
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import run_report
import run_scan
from helpers import BROKEN_SHOP
from web import jobs as checks
from web import uploads
from web import wording as w
from web.server import create_app
from web_helpers import AGENT_3_KEYS, saved, scanned, with_keys

KEY = "sk-proj-Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4zAb7cDe0fGh3iJk6lMn"   # shaped like an OpenAI key, and not one


# ---------------------------------------------------------------------------
# Archives, built here
# ---------------------------------------------------------------------------

def archive(files: dict[str, bytes], method: int = zipfile.ZIP_DEFLATED, infos=()) -> bytes:
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")                   # zipfile warns of a duplicate name, which a test wants
        with zipfile.ZipFile(buffer, "w", method) as built:
            for name, data in files.items():
                built.writestr(name, data)
            for info, data in infos:
                built.writestr(info, data)
    return buffer.getvalue()


def fixture_files(top: str = "broken_shop-main/") -> dict[str, bytes]:
    """broken_shop's files, as GitHub's Download ZIP lays them out: under one folder named after the repo."""
    return {top + path.relative_to(BROKEN_SHOP).as_posix(): path.read_bytes()
            for path in sorted(BROKEN_SHOP.rglob("*")) if path.is_file()}


def entry(name: str, data: bytes = b"x = 1\n", **fields) -> tuple[zipfile.ZipInfo, bytes]:
    info = zipfile.ZipInfo("placeholder")
    info.filename = name                                  # as given, even where ZipInfo would tidy it
    for field, value in fields.items():
        setattr(info, field, value)
    return info, data


def with_method(data: bytes, method: int) -> bytes:
    """A stored archive with its compression method rewritten in both headers, as another tool might write it."""
    patched = bytearray(data)
    local, central = patched.find(b"PK\x03\x04"), patched.find(b"PK\x01\x02")
    patched[local + 8:local + 10] = method.to_bytes(2, "little")
    patched[central + 10:central + 12] = method.to_bytes(2, "little")
    return bytes(patched)


def encrypted(data: bytes) -> bytes:
    """An archive whose one entry says it is password-protected, in both headers: zipfile won't write that flag."""
    patched = bytearray(data)
    local, central = patched.find(b"PK\x03\x04"), patched.find(b"PK\x01\x02")
    patched[local + 6] |= 0x1
    patched[central + 8] |= 0x1
    return bytes(patched)


def damaged(data: bytes) -> bytes:
    """An archive whose central directory is whole and whose first entry's compressed bytes are not."""
    patched = bytearray(data)
    start = patched.find(b"PK\x03\x04")
    name_length = int.from_bytes(patched[start + 26:start + 28], "little")
    extra_length = int.from_bytes(patched[start + 28:start + 30], "little")
    body = start + 30 + name_length + extra_length
    for offset in range(body, body + 12):
        patched[offset] ^= 0xFF
    return bytes(patched)


# ---------------------------------------------------------------------------
# The server, with the scan recording what it was handed
# ---------------------------------------------------------------------------

@pytest.fixture
def temp(monkeypatch, tmp_path) -> Path:
    """The system's temp folder, moved here, so every upload's folder can be seen, and seen to be gone."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


@pytest.fixture
def client(monkeypatch, temp):
    monkeypatch.setattr(checks, "problems", lambda: [])
    made = create_app(checks.Jobs(background=lambda work: work()))
    yield TestClient(made, base_url="http://127.0.0.1:8000")
    made.state.jobs.close()


@pytest.fixture
def scans(monkeypatch):
    """The scan, recording the folder it was handed and the files in it at that moment, answering from a saved run."""
    seen = []

    def scan(target):
        folder = Path(target)
        seen.append({"folder": folder, "files": sorted(path.relative_to(folder).as_posix()
                                                       for path in folder.rglob("*") if path.is_file()),
                     "links": [path for path in folder.rglob("*") if path.is_symlink()]})
        return scanned(saved())

    monkeypatch.setattr(run_scan, "scan_target", scan)
    return seen


def send(client, data: bytes, name: str = "broken_shop-main.zip", content_type: str = "application/zip"):
    return client.post("/api/upload", params={"name": name}, content=data, headers={"content-type": content_type})


# ---------------------------------------------------------------------------
# An archive that is fine
# ---------------------------------------------------------------------------

def test_a_github_style_archive_is_scanned_inside_its_top_folder_and_deleted_once_the_scan_is_over(client, scans,
                                                                                                 temp):
    data = archive(fixture_files())
    started = send(client, data)

    assert started.status_code == 201
    [scan] = scans
    assert scan["folder"].name == "broken_shop-main"                    # inside the one folder at the top
    assert scan["files"] == sorted(path.relative_to(BROKEN_SHOP).as_posix()
                                   for path in BROKEN_SHOP.rglob("*") if path.is_file())
    assert list(temp.iterdir()) == []                                   # the archive and its code are gone

    job = client.get(f"/api/jobs/{started.json()['id']}").json()
    record = {"file_name": "broken_shop-main.zip", "sha256": hashlib.sha256(data).hexdigest()}
    assert job["status"] == "awaiting_answers" and job["questions"]
    assert job["repo"]["source"] == "upload" and job["repo"]["upload"] == record and job["repo"]["url"] is None
    assert client.get(f"/api/jobs/{job['id']}/state").json()["upload"] == record


def test_an_archive_with_files_at_its_top_is_scanned_where_it_unpacks(client, scans):
    send(client, archive({"app.py": b"email = None\n", "models/user.py": b"phone = None\n"}), name="shop.zip")

    [scan] = scans
    assert scan["folder"].name == "shop" and scan["files"] == ["app.py", "models/user.py"]


def test_the_real_scan_reads_an_upload_and_its_folder_is_deleted_even_when_the_check_then_stops(client, temp):
    """No stub: scan_target scans the unpacked folder as it scans any folder. With no key in any test, labelling fails
    and the check stops at the Reader; the folder is gone all the same, and the record still names the archive."""
    data = archive(fixture_files())
    job = send(client, data).json()

    stopped = client.get(f"/api/jobs/{job['id']}").json()
    assert (stopped["status"], stopped["error"]["kind"]) == ("failed", w.AI_UNAVAILABLE)
    assert list(temp.iterdir()) == []
    state = client.get(f"/api/jobs/{job['id']}/state").json()
    assert state["upload"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert state["repo"]["commit_sha"] is None and state["repo"]["files_scanned"] > 0


def test_a_whole_check_runs_from_an_upload(client, monkeypatch, scans):
    from judge import gate
    from judge_helpers import OfflineJudge, applies_to_all
    from tenacity import wait_none
    monkeypatch.setattr(gate, "RETRY_WAIT", wait_none())
    monkeypatch.setattr(gate, "make_client", OfflineJudge(applies_to_all).client)
    run = saved()
    monkeypatch.setattr(run_report, "researcher", lambda state: with_keys(state, run, AGENT_3_KEYS))
    job = send(client, archive(fixture_files())).json()

    answered = client.post(f"/api/jobs/{job['id']}/answers", json={"answers": {}})
    done = client.get(f"/api/jobs/{job['id']}").json()
    assert answered.status_code == 202 and done["status"] == "done" and done["report"]["verdict"]
    assert client.get(f"/api/jobs/{job['id']}/state").json()["upload"]["file_name"] == "broken_shop-main.zip"


def test_macos_metadata_is_left_out(client, scans):
    send(client, archive({"shop/app.py": b"x = 1\n", "__MACOSX/shop/._app.py": b"\x00\x05\x16\x07"}), name="shop.zip")

    [scan] = scans
    assert scan["folder"].name == "shop" and scan["files"] == ["app.py"]


def test_a_symbolic_link_in_the_archive_is_never_created(client, scans):
    link = entry("shop/docs/readme.py", b"../../../outside.py", external_attr=(stat.S_IFLNK | 0o777) << 16,
                 create_system=3)
    send(client, archive({"shop/app.py": b"x = 1\n"}, infos=[link]), name="shop.zip")

    [scan] = scans
    assert scan["files"] == ["app.py"] and scan["links"] == []


def test_the_name_recorded_is_the_files_own_and_holds_no_secret(client, scans):
    job = send(client, archive({"app.py": b"x = 1\n"}), name=f"../../SomeOtherFolder/{KEY}.zip").json()

    state = client.get(f"/api/jobs/{job['id']}/state").text
    assert KEY not in state
    assert "SomeOtherFolder" not in state
    assert json.loads(state)["upload"]["file_name"] == "[REDACTED].zip"


# ---------------------------------------------------------------------------
# Each refusal, before anything is unpacked, and nothing left behind
# ---------------------------------------------------------------------------

def refused_with(answered, status: int, kind: str, message: str) -> None:
    assert answered.status_code == status, answered.text
    error = answered.json()["error"]
    assert (error["kind"], error["title"], error["message"]) == (kind, w.TITLES[kind], message)


@pytest.mark.parametrize("name, content_type, status, message", [
    ("code.tar.gz", "application/zip", 400, w.NOT_A_ZIP_MESSAGE),
    ("", "application/zip", 400, w.NOT_A_ZIP_MESSAGE),
    ("shop.zip", "text/plain", 415, w.NOT_A_ZIP_MESSAGE),             # nor can another site's form send it
    ("shop.zip", "multipart/form-data; boundary=x", 415, w.NOT_A_ZIP_MESSAGE),
])
def test_only_a_zip_is_taken(client, scans, temp, name, content_type, status, message):
    refused_with(send(client, archive({"app.py": b"x = 1\n"}), name=name, content_type=content_type),
                 status, w.NOT_A_ZIP, message)
    assert scans == [] and list(temp.iterdir()) == []


@pytest.mark.parametrize("data, message", [
    (b"This is not an archive, whatever its name says.", w.NOT_A_ZIP_CONTENT_MESSAGE),
    (archive({}), w.EMPTY_ARCHIVE_MESSAGE),
    (archive({"shop/": b"", "shop/empty/": b""}), w.EMPTY_ARCHIVE_MESSAGE),
])
def test_a_file_named_zip_that_is_no_archive_or_holds_no_file_is_refused(client, scans, temp, data, message):
    refused_with(send(client, data), 400, w.NOT_A_ZIP, message)
    assert scans == [] and list(temp.iterdir()) == []


def test_an_upload_over_the_limit_is_refused_by_its_declared_length(client, scans, temp, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 1000)
    refused_with(send(client, b"PK" + b"\x00" * 2000), 413, w.TOO_LARGE, w.UPLOAD_TOO_LARGE_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == []


def test_an_upload_over_the_limit_is_stopped_as_it_arrives_when_it_declares_no_length(client, scans, temp,
                                                                                       monkeypatch):
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 1000)

    def chunks():
        for _ in range(10):
            yield b"\x00" * 500

    answered = client.post("/api/upload", params={"name": "shop.zip"}, content=chunks(),
                           headers={"content-type": "application/zip"})
    refused_with(answered, 413, w.TOO_LARGE, w.UPLOAD_TOO_LARGE_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == []


@pytest.mark.parametrize("limit, value, message", [
    ("MAX_UNPACKED_BYTES", 100, w.UNPACKS_TOO_LARGE_MESSAGE),
    ("MAX_ENTRIES", 2, w.TOO_MANY_ENTRIES_MESSAGE),
])
def test_a_small_archive_that_would_unpack_to_too_much_is_refused_before_anything_is_written(
        client, scans, temp, monkeypatch, limit, value, message):
    """A zip bomb, in miniature: three entries of compressible text declare far more than the archive's own size."""
    monkeypatch.setattr(uploads, limit, value)
    data = archive({f"shop/{number}.py": b"x" * 1000 for number in range(3)})
    assert len(data) < 1000
    refused_with(send(client, data), 413, w.TOO_LARGE, message)
    assert scans == [] and list(temp.iterdir()) == []


@pytest.mark.parametrize("limit, value", [("MAX_ENTRIES", 2), ("MAX_DIRECTORY_BYTES", 100)])
def test_a_directory_listing_too_many_entries_is_refused_before_it_is_read(client, scans, temp, monkeypatch, limit,
                                                                           value):
    """zipfile builds an object per directory entry before any count can be checked, so a small upload listing
    millions of entries would fill memory. Its end record says how many and how big, and is read first."""
    data = archive({f"shop/{number}.py": b"" for number in range(3)})
    monkeypatch.setattr(uploads, limit, value)

    def parsed(*args, **options):
        raise AssertionError("the directory was parsed before its size was checked")
    monkeypatch.setattr(uploads.zipfile, "ZipFile", parsed)

    refused_with(send(client, data, name="shop.zip"), 413, w.TOO_LARGE, w.TOO_MANY_ENTRIES_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == []


def test_an_end_record_that_under_declares_its_entries_is_caught_by_counting_what_was_read(client, scans, temp,
                                                                                           monkeypatch):
    """zipfile reads the directory by its size, not by the count the end record gives, so a record claiming one entry
    can list three. The count of the entries actually read is checked too."""
    patched = bytearray(archive({f"shop/{number}.py": b"" for number in range(3)}))
    end = patched.rfind(b"PK\x05\x06")
    patched[end + 8:end + 12] = (1).to_bytes(2, "little") * 2          # entries on this disk, and in total
    monkeypatch.setattr(uploads, "MAX_ENTRIES", 2)

    refused_with(send(client, bytes(patched), name="shop.zip"), 413, w.TOO_LARGE, w.TOO_MANY_ENTRIES_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == []


@pytest.mark.parametrize("name", ["../evil.py", "shop/../../evil.py", "/etc/evil.py", "C:/evil.py", "c:evil.py",
                                  "shop\\..\\..\\evil.py", "shop/CON", "shop/aux.py", "shop/nul.txt", "shop/com1.js",
                                  "shop/a:b.py", "shop/evil. ", "shop/evil.", "shop/..", "shop/./../evil.py"])
def test_an_entry_that_would_land_outside_its_folder_or_on_a_device_refuses_the_archive(client, scans, temp, name):
    """Zip slip: nothing from the archive is written, inside the folder or out of it."""
    refused_with(send(client, archive({"shop/app.py": b"x = 1\n"}, infos=[entry(name)]), name="shop.zip"),
                 400, w.UNSAFE, w.UNSAFE_PATH_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == []
    assert not (temp.parent / "evil.py").exists()


@pytest.mark.parametrize("data, message", [
    (encrypted(archive({"shop/app.py": b"x = 1\n"})), w.ENCRYPTED_MESSAGE),
    (archive({}, infos=[entry("shop/app.py"), entry("shop/app.py")]), w.DUPLICATE_MESSAGE),
    (archive({}, infos=[entry("shop/App.py"), entry("shop/app.py")]), w.DUPLICATE_MESSAGE),
])
def test_an_archive_that_cant_be_unpacked_as_a_whole_is_refused(client, scans, temp, data, message):
    refused_with(send(client, data, name="shop.zip"), 400, w.UNSAFE, message)
    assert scans == [] and list(temp.iterdir()) == []


def test_a_compression_python_cant_read_is_refused(client, scans, temp):
    data = with_method(archive({"shop/app.py": b"x = 1\n"}, method=zipfile.ZIP_STORED), 99)
    refused_with(send(client, data, name="shop.zip"), 400, w.UNSAFE, w.COMPRESSION_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == []


def test_a_server_that_cant_run_a_check_takes_no_upload(monkeypatch, temp, scans):
    made = create_app(checks.Jobs(background=lambda work: work()))
    try:
        answered = send(TestClient(made, base_url="http://127.0.0.1:8000"), archive({"app.py": b"x = 1\n"}))
    finally:
        made.state.jobs.close()
    assert answered.status_code == 503 and answered.json()["error"]["kind"] == w.SERVER_SETUP
    assert scans == [] and list(temp.iterdir()) == []


# ---------------------------------------------------------------------------
# The second guards, while unpacking: what the central directory couldn't show
# ---------------------------------------------------------------------------

def failed_job(client, data: bytes, name: str = "shop.zip") -> dict:
    started = send(client, data, name=name)
    assert started.status_code == 201, started.text
    return client.get(f"/api/jobs/{started.json()['id']}").json()


def test_damaged_data_is_refused_while_unpacking_and_the_folder_is_deleted(client, scans, temp):
    job = failed_job(client, damaged(archive({"shop/app.py": b"email = None\n" * 200})))

    assert (job["status"], job["error"]["kind"], job["error"]["message"]) == ("failed", w.UNSAFE, w.DAMAGED_MESSAGE)
    assert job["error"]["retry"] is None and scans == [] and list(temp.iterdir()) == []


def test_the_bytes_written_are_counted_even_if_the_directory_under_declares_them(client, scans, temp, monkeypatch):
    """The declared sizes pass the first check here; the written bytes are counted too, against the same limit."""
    monkeypatch.setattr(uploads, "check", lambda upload: None)
    monkeypatch.setattr(uploads, "MAX_UNPACKED_BYTES", 100)
    job = failed_job(client, archive({"shop/app.py": b"x" * 1000}))

    assert (job["error"]["kind"], job["error"]["message"]) == (w.TOO_LARGE, w.UNPACKS_TOO_LARGE_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == []


def test_a_path_is_checked_again_as_it_is_written(client, scans, temp, monkeypatch):
    monkeypatch.setattr(uploads, "check", lambda upload: None)
    job = failed_job(client, archive({}, infos=[entry("shop/app.py"), entry("../evil.py")]))

    assert (job["error"]["kind"], job["error"]["message"]) == (w.UNSAFE, w.UNSAFE_PATH_MESSAGE)
    assert scans == [] and list(temp.iterdir()) == [] and not (temp.parent / "evil.py").exists()


# ---------------------------------------------------------------------------
# The rules themselves
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, parts", [
    ("shop/app.py", ("shop", "app.py")),
    ("shop/./models/user.py", ("shop", "models", "user.py")),
    ("shop//app.py", ("shop", "app.py")),
    ("shop/", ("shop",)),
    ("رقم_الهوية.py", ("رقم_الهوية.py",)),
])
def test_a_name_inside_the_folder_is_kept_as_it_is(name, parts):
    assert uploads.safe_parts(name) == parts


def test_the_file_name_is_its_last_part_and_never_too_long():
    assert uploads.name_of("C:\\Users\\me\\Downloads\\shop-main.zip") == "shop-main.zip"
    assert uploads.name_of("../../shop.zip") == "shop.zip"
    assert len(uploads.name_of("a" * 400 + ".zip")) == 255
