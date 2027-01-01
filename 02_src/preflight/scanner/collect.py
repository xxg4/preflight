"""Gather the files worth scanning from a local folder.

Nothing is left out silently. Skip-list hits are logged at DEBUG. Anything that
could hide evidence (too big, binary, unreadable, a link out of the folder,
undecodable bytes) is logged at WARNING, and so is a bundled copy of a published
library, which isn't read as the founder's code. Every record carries the
repo-relative path as ``record.path``.
"""

import codecs
import fnmatch
import logging
import os
import re
from pathlib import Path

from scanner import keywords

logger = logging.getLogger(__name__)

# git's own test: a NUL byte in the first 8000 bytes means the file is binary.
# What a binary skip says, in scan_status.skipped too. Agent 5 reads it there to tell a database file, which no finder
# was meant to read, from code a finder missed.
BINARY_SKIP = "skipped, binary content that may hold data the scanner can't read"
BINARY_SNIFF_BYTES = 8000
UTF16_BOMS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)

# What a bundled library's skip says, in scan_status.skipped too (keywords.py has the four tests and the list).
# bundled_library() reads the library back out of a skipped entry's reason, for Agent 1's own
# E10, Agent 2's consent trigger, Agent 4's payload and Agent 5's all-clear: a published library is not the founder's
# code, and not where their consent code, their storage or their routes could be.
BUNDLED_SKIP = "skipped, part of a bundled copy of {library}, identified by the library's licence banner and name"
_BUNDLED_REASON = re.compile(re.escape(BUNDLED_SKIP).replace(re.escape("{library}"), "(?P<library>.+?)") + "$")
_LIBRARIES = {library: (tuple(re.compile(pattern) for pattern in patterns), name)
              for library, (patterns, name) in keywords.BUNDLED_LIBRARIES.items()}


def bundled_library(reason: str) -> str | None:
    """The library a skipped entry's reason says the file is part of, or None when it says anything else."""
    found = _BUNDLED_REASON.search(str(reason))
    return found["library"] if found else None


def collect_files(root: str | os.PathLike[str]) -> dict[str, str]:
    """Return ``{path: text}`` for every file worth scanning under ``root``, sorted by path.

    Paths are relative to ``root`` and use forward slashes. Text is read as UTF-8, or as
    UTF-16 when the file starts with a UTF-16 byte-order mark, and every line ending
    becomes ``\\n``. So ``text.split("\\n")[n - 1]`` is line ``n``, counted the way
    Python's ``ast`` and code editors count it. Don't use ``str.splitlines()`` on this
    text: it also splits on form feeds and other characters that don't end a line.
    """
    folder = Path(root)
    if not folder.exists():
        raise FileNotFoundError(f"No such folder: {folder}")
    if not folder.is_dir():
        raise NotADirectoryError(f"Not a folder: {folder}")
    folder = folder.resolve()

    def log_unlistable(error: OSError) -> None:
        rel = Path(os.path.relpath(error.filename or folder, folder)).as_posix()
        _log(logging.WARNING, rel, "skipped folder, could not list it (%s)", error.strerror)

    collected: dict[str, str] = {}
    banners: dict[tuple[str, str], bool] = {}   # (folder, library): whether that folder holds the library's banner
    for dirpath, dirnames, filenames in os.walk(folder, onerror=log_unlistable):
        here = Path(dirpath)
        dirnames[:] = [name for name in dirnames if _should_enter(here / name, folder)]
        for name in filenames:
            path = here / name
            rel = path.relative_to(folder).as_posix()
            text = _read_text(path, rel, folder, banners)
            if text is not None:
                collected[rel] = text
    return dict(sorted(collected.items()))


def _should_enter(path: Path, folder: Path) -> bool:
    rel = path.relative_to(folder).as_posix()
    if path.name in keywords.SKIP_DIRS:
        _log(logging.DEBUG, rel, "skipped folder (on the skip list)")
        return False
    return not _is_link(path, rel, folder)


def _read_text(path: Path, rel: str, folder: Path, banners: dict[tuple[str, str], bool]) -> str | None:
    if path.name in keywords.SKIP_FILE_NAMES or path.name.endswith(keywords.SKIP_FILE_SUFFIXES):
        _log(logging.DEBUG, rel, "skipped (on the skip list)")
        return None
    extension = path.suffix.lower()
    if extension in keywords.SKIP_EXTENSIONS:
        _log(logging.DEBUG, rel, "skipped (%s files are never scanned)", extension)
        return None
    if _in_config_only_dir(rel) and not _is_infra_file(path.name):
        _log(logging.DEBUG, rel, "skipped (build output: only infrastructure files are read here)")
        return None
    if path.is_symlink() and _is_link(path, rel, folder):
        return None
    try:
        size = path.stat().st_size
        library = _bundled_library(path, rel, size > keywords.MAX_FILE_BYTES, banners)
        if library:
            # The library is named on the record, so a command line can fold these out of the terminal: flask-base's
            # CKEditor alone is 142 files. Each is still one entry in scan_status.skipped.
            logger.warning("%s: " + BUNDLED_SKIP.format(library=library), rel,
                           extra={"path": rel, "bundled_library": library})
            return None
        if size > keywords.MAX_FILE_BYTES:
            _log(logging.WARNING, rel, "skipped, %d bytes is over the %d-byte limit", size, keywords.MAX_FILE_BYTES)
            return None
        data = path.read_bytes()
    except OSError as error:
        _log(logging.WARNING, rel, "skipped, could not read it (%s)", error.strerror or error)
        return None
    return _decode(data, rel)


def _bundled_library(path: Path, rel: str, oversized: bool, banners: dict[tuple[str, str], bool]) -> str | None:
    """The published library this file is part of, or None. keywords.BUNDLED_LIBRARIES has the four tests and the list.

    A .js or .css file of any size passes on its own banner and name. A file under the size limit gets one amendment:
    it may also be a stylesheet source (.scss, .sass, .less), and it also passes by sitting
    inside a folder named for the library that directly holds a file with the library's banner, because Bootstrap's
    _images.scss carries no banner and bootstrap.scss beside it does. A file too big to read has to carry the banner
    itself.
    """
    parts = rel.split("/")
    static = next((index for index, part in enumerate(parts[:-1]) if part.lower() in keywords.STATIC_ASSET_FOLDERS),
                  None)
    extension = path.suffix.lower()
    if static is None or extension not in keywords.BUNDLED_EXTENSIONS + keywords.BUNDLED_SOURCE_EXTENSIONS:
        return None
    if oversized and extension not in keywords.BUNDLED_EXTENSIONS:
        return None
    named_in = [*parts[static + 1:-1], parts[-1]]             # the folders between the static folder and it, and itself
    banner = _banner(path)
    for library, (patterns, name) in _LIBRARIES.items():
        if _carries(banner, patterns) and any(name in _squashed(part) for part in named_in):
            return library
    if oversized:
        return None
    for index in range(len(parts) - 2, static, -1):          # the nearest folder first
        for library, (patterns, name) in _LIBRARIES.items():
            if name in _squashed(parts[index]) and _holds_banner(path.parents[len(parts) - 2 - index], library,
                                                                  patterns, banners):
                return library
    return None


def _holds_banner(folder: Path, library: str, patterns: tuple, banners: dict[tuple[str, str], bool]) -> bool:
    """Whether a folder directly holds a front-end file that opens with this library's banner. Links are not followed."""
    key = (str(folder), library)
    if key not in banners:
        try:
            with os.scandir(folder) as entries:
                candidates = [Path(entry.path) for entry in entries if entry.is_file(follow_symlinks=False)
                              and Path(entry.name).suffix.lower() in keywords.BUNDLED_EXTENSIONS
                              + keywords.BUNDLED_SOURCE_EXTENSIONS]
        except OSError:
            candidates = []
        banners[key] = any(_carries(_banner(candidate), patterns) for candidate in sorted(candidates))
    return banners[key]


def _banner(path: Path) -> str:
    """A file's first BUNDLED_BANNER_BYTES as text, where a library's licence banner sits; "" when it can't be read."""
    try:
        with open(path, "rb") as opened:
            return opened.read(keywords.BUNDLED_BANNER_BYTES).decode("utf-8-sig", errors="replace")
    except OSError:
        return ""


def _carries(banner: str, patterns: tuple) -> bool:
    return bool(banner) and all(pattern.search(banner) for pattern in patterns)


def _squashed(name: str) -> str:
    """A file or folder name with case and punctuation ignored: font-awesome-4.7.0 becomes fontawesome470."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _in_config_only_dir(rel: str) -> bool:
    return any(part in keywords.CONFIG_ONLY_DIRS for part in rel.split("/")[:-1])


def _is_infra_file(name: str) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), pattern.lower()) for pattern in keywords.INFRA_FILE_PATTERNS)


def _is_link(path: Path, rel: str, folder: Path) -> bool:
    """Never follow links. One that points outside the folder could expose the scanning machine's own files.

    Resolving the path also catches Windows junctions, which ``is_symlink()`` misses before Python 3.12.
    """
    target = path.resolve()
    if not target.is_relative_to(folder):
        _log(logging.WARNING, rel, "skipped, link points outside the scanned folder to %s", target)
        return True
    if path.is_symlink():
        _log(logging.DEBUG, rel, "skipped, link to %s, which is scanned at its real path", target.relative_to(folder).as_posix())
        return True
    return False


def _decode(data: bytes, rel: str) -> str | None:
    if data.startswith(UTF16_BOMS):
        encoding, name = "utf-16", "UTF-16"
    elif b"\x00" in data[:BINARY_SNIFF_BYTES]:
        _log(logging.WARNING, rel, BINARY_SKIP)
        return None
    else:
        encoding, name = "utf-8-sig", "UTF-8"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as error:
        line = _normalise_newlines(data[: error.start].decode(encoding, errors="replace")).count("\n") + 1
        _log(logging.WARNING, rel, "kept, but line %d is not valid %s, so undecodable bytes became U+FFFD", line, name)
        text = data.decode(encoding, errors="replace")
    return _normalise_newlines(text)


def _normalise_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _log(level: int, rel: str, message: str, *args: object) -> None:
    logger.log(level, "%s: " + message, rel, *args, extra={"path": rel})
