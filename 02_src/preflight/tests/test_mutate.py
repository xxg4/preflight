"""mutate.py's command line: the groups are checked before anything is copied or run.

`mutate.py --help` once read --help as a group's name: it copied the repo, ran the whole suite on the copy for about
three minutes, and only then failed. The mutants themselves are checked by the clean-apply command in STATUS.md,
Commands, which counts each anchor in its file.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import mutate

RUNNER = Path(mutate.__file__).resolve()


@pytest.mark.parametrize("argv, code, said", [
    pytest.param(["--help"], 0, "usage: mutate.py GROUP", id="help"),
    pytest.param([], 1, "usage: mutate.py GROUP", id="no-group"),
    pytest.param(["web", "nope"], 1, "not a group: nope", id="not-a-group"),
])
def test_the_groups_are_checked_before_anything_is_copied(argv, code, said, tmp_path):
    ran = subprocess.run([sys.executable, str(RUNNER), *argv], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "TEMP": str(tmp_path), "TMP": str(tmp_path), "TMPDIR": str(tmp_path)})

    assert ran.returncode == code
    assert said in ran.stdout + ran.stderr and "web_uploads" in ran.stdout + ran.stderr    # the groups are listed
    assert list(tmp_path.iterdir()) == []                                                   # no copy was made


def test_the_groups_named_are_the_groups_run():
    assert mutate.asked(["web", "web_uploads"]) == ["web", "web_uploads"]
