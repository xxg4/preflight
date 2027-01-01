"""Path rules shared by more than one finder: which files are test code, which are documentation, and which are markup."""

import fnmatch
from pathlib import PurePosixPath

from scanner import keywords


def is_documentation(source: str) -> bool:
    """True for a legal or documentation file: prose about the code, never the code or its configuration.

    consent.py (E5) and storage.py (E6) skip these files by this one rule, so a deployment guide's example DATABASE_URL
    is never read as where the data lives. A requirements file is never documentation, whatever its extension.
    """
    path = PurePosixPath(source)
    name, suffix = path.name.lower(), path.suffix.lower()
    if _matches(name, keywords.REQUIREMENTS_FILE_PATTERNS) or (
        suffix == ".txt" and path.parent.name.lower() == keywords.REQUIREMENTS_FOLDER
    ):
        return False
    if suffix in keywords.DOCUMENTATION_EXTENSIONS:
        return True
    stem = name.split(".")[0]
    named = any(stem == legal or stem.startswith((legal + "-", legal + "_")) for legal in keywords.DOCUMENTATION_FILE_NAMES)
    return named and not suffix


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern.lower()) for pattern in patterns)


def is_markup(source: str) -> bool:
    """True for page markup or a stylesheet: what a page looks like, never where the app keeps its data.

    storage.py skips these: an e-commerce app's UI-kit page showed four pictures from
    its maker's S3 bucket, and each became "find out which region your storage is in". Storage is configured in code
    and configuration. consent.py still reads markup, because a consent checkbox lives in a template.
    """
    suffix = PurePosixPath(source).suffix.lower()
    return suffix in keywords.MARKUP_EXTENSIONS or suffix in keywords.STYLESHEET_EXTENSIONS


def is_test_file(source: str) -> bool:
    """True for test code: a file under a test folder (tests/, __tests__/, spec/) or named like a test (test_x.py, x.spec.ts)."""
    path = PurePosixPath(source)
    if any(folder.lower() in keywords.TEST_DIRS for folder in path.parts[:-1]):
        return True
    name = path.name.lower()
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in keywords.TEST_FILE_PATTERNS)
