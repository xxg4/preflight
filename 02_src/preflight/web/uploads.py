"""A private repo's code, uploaded as a .zip: received, checked, and unpacked into a temporary folder, safely.

The user's request: the design's "Private repository (.zip)" tab. The archive is scanned the way a local
folder is, through run_scan.scan_target, and deleted as soon as its scan is over, finished or not, as a clone is.
Nothing in an archive is trusted:

- **Zip slip.** Every entry must land inside the folder it is unpacked into. A name that is absolute, names a drive,
  climbs with "..", uses a backslash, names a Windows device, or holds a character Windows refuses in a name, is
  refused, and the whole archive with it. Each path is checked again, resolved, as it is written.
- **Zip bomb.** The upload is limited to 200 MB as it arrives. What it unpacks to and how many entries it holds are
  limited too: checked first against what the archive declares, before anything is written, and again against the
  bytes actually written, so a header that lies is caught by the second.
- **Symbolic links** are never created and never followed: a link's entry is skipped. Nothing unpacked is a link, so
  no later entry can be written through one.
- **Only a .zip**, by its name and by what it is. A password-protected entry, two entries with one name, or a
  compression Python can't read is refused as unsafe to unpack, rather than half-unpacked.

If the archive holds a single folder at its top, as GitHub's Download ZIP does, the scan reads inside it. macOS's
__MACOSX folder is resource-fork metadata, not code, and is left out. The file's name and a SHA-256 of its bytes are
what the saved state records in place of a commit (jobs.py).
"""

import hashlib
import logging
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from web import wording as w

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 200 * 1024 * 1024           # the design's "up to 200 MB"
MAX_UNPACKED_BYTES = 1024 * 1024 * 1024        # what the archive may unpack to
MAX_ENTRIES = 50_000                            # files and folders in it
# The directory that lists them: 46 bytes an entry before its name, and a generous 274 for the name and extra fields.
# zipfile reads the whole directory whatever count the end record declares, so its size is bounded as well.
MAX_DIRECTORY_BYTES = MAX_ENTRIES * 320
CHUNK_BYTES = 1024 * 1024

READABLE = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA)
# Names Windows gives to devices, whatever the extension: writing "CON.py" writes to the console.
DEVICES = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)
# What Windows refuses in a name, and a name ending in a dot or a space, which it silently changes.
REFUSED_CHARACTERS = re.compile(r'[<>:"|?*\x00-\x1f]|[. ]$')
MACOS_METADATA = "__MACOSX"


class Refused(ValueError):
    """The upload can't be scanned. kind is one of wording's upload kinds; the message says why, in the page's words."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind, self.message = kind, message


@dataclass
class Upload:
    """An archive received into its own temporary folder, which holds everything unpacked from it too."""
    folder: Path
    archive: Path
    name: str
    sha256: str
    size: int

    def record(self) -> dict:
        """What the saved state records of it, in place of a commit."""
        return {"file_name": self.name, "sha256": self.sha256}


def name_of(sent: str) -> str:
    """The archive's own name, from what the page sent: its last part only, and never more than 255 characters."""
    return PurePosixPath(sent.replace("\\", "/")).name[:255]


async def receive(chunks, name: str) -> Upload:
    """Write the body arriving in chunks to a new temporary folder, hashing it, and stop at the upload limit.

    Raises Refused, leaving nothing behind, for a name that isn't a .zip or a body over the limit.
    """
    if not name.lower().endswith(".zip"):
        raise Refused(w.NOT_A_ZIP, w.NOT_A_ZIP_MESSAGE)
    folder = Path(tempfile.mkdtemp(prefix="preflight_upload_"))
    archive, digest, size = folder / "upload.zip", hashlib.sha256(), 0
    try:
        with archive.open("xb") as out:
            async for chunk in chunks:
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise Refused(w.TOO_LARGE, w.UPLOAD_TOO_LARGE_MESSAGE)
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        discard_folder(folder)
        raise
    return Upload(folder=folder, archive=archive, name=name, sha256=digest.hexdigest(), size=size)


def check(upload: Upload) -> None:
    """Refuse an archive that isn't one, or that is unsafe to unpack, from its central directory alone.

    Nothing is written. The limits are checked against what the archive declares; unpack checks them again against
    what it writes. The directory itself is bounded first, from the record at the archive's end, because zipfile builds
    one object per directory entry before a count could be checked, and a small upload can hold millions of entries.
    """
    bounds = _directory_bounds(upload.archive)
    if bounds is None:
        raise Refused(w.NOT_A_ZIP, w.NOT_A_ZIP_CONTENT_MESSAGE)
    if bounds[0] > MAX_ENTRIES or bounds[1] > MAX_DIRECTORY_BYTES:
        raise Refused(w.TOO_LARGE, w.TOO_MANY_ENTRIES_MESSAGE)
    try:
        with zipfile.ZipFile(upload.archive) as archive:       # refuses a file with no zip directory at its end
            entries = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, EOFError):
        raise Refused(w.NOT_A_ZIP, w.NOT_A_ZIP_CONTENT_MESSAGE) from None
    kept = [entry for entry in entries if not _metadata(entry)]
    if not [entry for entry in kept if not entry.is_dir()]:
        raise Refused(w.NOT_A_ZIP, w.EMPTY_ARCHIVE_MESSAGE)
    if len(entries) > MAX_ENTRIES:
        raise Refused(w.TOO_LARGE, w.TOO_MANY_ENTRIES_MESSAGE)
    if sum(entry.file_size for entry in entries) > MAX_UNPACKED_BYTES:
        raise Refused(w.TOO_LARGE, w.UNPACKS_TOO_LARGE_MESSAGE)
    seen = set()
    for entry in kept:
        parts = safe_parts(entry.filename)
        if parts is None:
            raise Refused(w.UNSAFE, w.UNSAFE_PATH_MESSAGE)
        if entry.flag_bits & 0x1:
            raise Refused(w.UNSAFE, w.ENCRYPTED_MESSAGE)
        if entry.compress_type not in READABLE:
            raise Refused(w.UNSAFE, w.COMPRESSION_MESSAGE)
        key = "/".join(parts).lower()             # Windows and macOS don't tell "A.py" from "a.py"
        if key in seen:
            raise Refused(w.UNSAFE, w.DUPLICATE_MESSAGE)
        seen.add(key)


def safe_parts(name: str) -> tuple[str, ...] | None:
    """The folders and file an entry's name places it at, inside the folder it is unpacked into; or None when the name
    could place it anywhere else, or names something Windows would not write as a plain file."""
    if not name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = tuple(part for part in name.split("/") if part not in ("", "."))
    if not parts:
        return None
    for part in parts:
        if part == ".." or DEVICES.match(part) or REFUSED_CHARACTERS.search(part):
            return None
    return parts


def unpack(upload: Upload) -> Path:
    """Unpack a checked archive into its upload's folder, and return the folder to scan.

    Directories are made, files are written with exclusive creation, links are skipped, and every byte written counts
    toward the unpacked limit. The archive itself is deleted once it is unpacked. Raises Refused for anything check
    could not see: a header that lied about a size, damaged data, or a path that resolves outside the folder.
    """
    target = upload.folder / (_folder_name(upload.name) or "code")
    target.mkdir()
    root, written = target.resolve(), 0
    try:
        with zipfile.ZipFile(upload.archive) as archive:
            for entry in archive.infolist():
                if _metadata(entry) or _is_link(entry):
                    continue
                parts = safe_parts(entry.filename)
                if parts is None:
                    raise Refused(w.UNSAFE, w.UNSAFE_PATH_MESSAGE)
                path = target.joinpath(*parts)
                if not path.resolve().is_relative_to(root):
                    raise Refused(w.UNSAFE, w.UNSAFE_PATH_MESSAGE)
                if entry.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, path.open("xb") as out:
                    while chunk := source.read(CHUNK_BYTES):
                        written += len(chunk)
                        if written > MAX_UNPACKED_BYTES:
                            raise Refused(w.TOO_LARGE, w.UNPACKS_TOO_LARGE_MESSAGE)
                        out.write(chunk)
    except Refused:
        raise
    except Exception as error:  # noqa: BLE001 - a bad CRC, a decompressor's own error, a path too long: all "can't unpack"
        logger.warning("an uploaded archive couldn't be unpacked (%s)", type(error).__name__)
        raise Refused(w.UNSAFE, w.DAMAGED_MESSAGE) from None
    finally:
        upload.archive.unlink(missing_ok=True)
    return _inside_single_folder(target)


def discard(upload: Upload) -> None:
    """Delete everything of an upload: the archive, if it is still there, and all it unpacked to."""
    discard_folder(upload.folder)


def discard_folder(folder: Path) -> None:
    def writable_and_retry(function, path, _):
        Path(path).chmod(stat.S_IWRITE)
        function(path)

    shutil.rmtree(folder, onerror=writable_and_retry)


def _directory_bounds(archive: Path) -> tuple[int, int] | None:
    """(the entries the archive's end record declares, the size of its directory in bytes), or None when it has no end
    record. Read with zipfile's own reader of that record, which handles Zip64, before the directory is parsed."""
    try:
        with archive.open("rb") as handle:
            record = zipfile._EndRecData(handle)
    except OSError:
        return None
    if not record:
        return None
    return record[zipfile._ECD_ENTRIES_TOTAL], record[zipfile._ECD_SIZE]


def _inside_single_folder(target: Path) -> Path:
    """The one folder at the archive's top, as GitHub's Download ZIP makes, or the folder it unpacked into."""
    inside = list(target.iterdir())
    return inside[0] if len(inside) == 1 and inside[0].is_dir() else target


def _metadata(entry: zipfile.ZipInfo) -> bool:
    return entry.filename.split("/", 1)[0] == MACOS_METADATA


def _is_link(entry: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(entry.external_attr >> 16)


def _folder_name(name: str) -> str:
    """The folder an archive unpacks into, named after the file, in characters every file system accepts."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", name[:-len(".zip")] if name.lower().endswith(".zip") else name).strip("._")
