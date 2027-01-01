"""Check that every source, line and snippet cited in EXPECTED.md matches the fixture files.

Run from the repo root with the venv Python: preflight/.venv/Scripts/python.exe preflight/tests/check_expected.py
Re-run it after editing EXPECTED.md or a fixture. It prints warnings, failures and a check count; exit code 1 on failure.
"""
import io
import re
import sys
import tokenize
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
FIXTURES = PROJECT / "test_repos"
KEY = PROJECT / "tests" / "EXPECTED.md"
FIXTURE_NAMES = ("broken_shop", "clean_shop", "clean_shop_js")

failures: list[str] = []
warnings: list[str] = []
checked = 0


def file_lines(fixture: str, rel: str) -> list[str] | None:
    path = FIXTURES / fixture / rel
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else None


def line_spec(spec: str) -> list[int] | None:
    numbers: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        span = re.fullmatch(r"(\d+)\s*[–-]\s*(\d+)", part)
        if span:
            numbers.extend(range(int(span.group(1)), int(span.group(2)) + 1))
        elif part.isdigit():
            numbers.append(int(part))
        else:
            return None
    return numbers


def ticks(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def row_cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


# ---- walk EXPECTED.md tables -------------------------------------------------
md = KEY.read_text(encoding="utf-8").splitlines()
fixture = None
section = None
header: list[str] | None = None
collector_lists: dict[str, list[str]] = {}
files_scanned: dict[str, int] = {}

i = 0
while i < len(md):
    text = md[i]
    if text.startswith("## "):
        name = text[3:].strip()
        fixture = name if name in FIXTURE_NAMES else None
        header = None
    elif text.startswith("### "):
        section = text[4:].strip()
        header = None
    elif text.startswith("```text") and fixture and section == "Collector":
        block = []
        i += 1
        while not md[i].startswith("```"):
            block.append(md[i].strip())
            i += 1
        collector_lists[fixture] = block
    elif text.startswith("|"):
        if i + 1 < len(md) and re.fullmatch(r"\|(\s*-+\s*\|)+", md[i + 1].strip()):
            header = [h.lower() for h in row_cells(text)]
            i += 2
            continue
        if header and fixture:
            cells = dict(zip(header, row_cells(text)))
            if cells.get("key") == "`files_scanned`":
                files_scanned[fixture] = int(ticks(cells["expected"])[0])
            if "source" in cells and "line" in cells and ticks(cells["source"]):
                src = ticks(cells["source"])[0]
                numbers = line_spec(cells["line"])
                where = f"{fixture}/{src}:{cells['line']} [{section}]"
                content = file_lines(fixture, src)
                if content is None:
                    failures.append(f"{where}: file does not exist")
                elif numbers is None:
                    failures.append(f"{where}: unparseable line spec")
                else:
                    for n in numbers:
                        checked += 1
                        if not 1 <= n <= len(content) or not content[n - 1].strip():
                            failures.append(f"{where}: line {n} missing or blank")
                    refs = [content[n - 1] for n in numbers if 1 <= n <= len(content)]
                    joined = "\n".join(refs)
                    if "snippet" in cells:
                        checked += 1
                        want = ticks(cells["snippet"])[0]
                        if len(refs) != 1 or refs[0].strip() != want:
                            failures.append(f"{where}: snippet mismatch\n  key : {want}\n  file: {joined.strip()}")
                    for col in ("line contains", "signal must contain", "field"):
                        if col in cells:
                            checked += 1
                            want = ticks(cells[col])[0]
                            if want not in joined:
                                failures.append(f"{where}: {col} {want!r} not on that line")
                    if "package" in cells:
                        checked += 1
                        want = ticks(cells["package"])[0]
                        if want.lower() not in joined.lower():
                            failures.append(f"{where}: package {want!r} not on that line")
                    if "route" in cells:
                        checked += 1
                        method, path = ticks(cells["route"])[0].split(" ", 1)
                        # The decorator writes the path after its blueprint's url_prefix, so a literal on the line ends it.
                        rules = re.findall(r'"([^"]*)"', joined)
                        declared = any(path == rule or (rule and path.endswith("/" + rule.lstrip("/"))) for rule in rules)
                        if not declared or method.lower() not in joined.lower():
                            failures.append(f"{where}: route {method} {path} not declared on that line")
                    if "what" in cells:
                        for token in ticks(cells["what"]):
                            if token not in joined:
                                warnings.append(f"{where}: guard token {token!r} not literally on those lines")
    i += 1

# ---- collector lists and files_scanned ------------------------------------------
for name in FIXTURE_NAMES:
    root = FIXTURES / name
    on_disk = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.suffix != ".png")
    checked += 1
    if collector_lists.get(name) != on_disk:
        failures.append(f"{name}: collector list {collector_lists.get(name)} != text files on disk {on_disk}")
    checked += 1
    if files_scanned.get(name) != len(on_disk):
        failures.append(f"{name}: files_scanned {files_scanned.get(name)} != {len(on_disk)}")

# ---- claim: signup.html fails to decode under the Windows default code page ----
template = FIXTURES / "clean_shop" / "app" / "templates" / "signup.html"
checked += 1
try:
    template.read_bytes().decode("cp1252")
    failures.append("signup.html decoded under cp1252; the key claims it fails")
except UnicodeDecodeError:
    pass

# ---- claim: consent terms outside comments --------------------------------------
TERMS = re.compile(r"\b(consent\w*|opt in|agree\w*|tos accepted|privacy policy|terms)\b|أوافق|سياسة الخصوصية|الشروط والأحكام|شروط وأحكام|شروط الاستخدام")


def code_part(path: Path) -> dict[int, str]:
    text = path.read_text(encoding="utf-8")
    lines = dict(enumerate(text.splitlines(), start=1))
    if path.suffix == ".py":
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                row, col = tok.start
                lines[row] = lines[row][:col]
    elif path.suffix != ".html":
        lines = {n: re.sub(r"(^|\s)#.*$", "", s) for n, s in lines.items()}
    return lines


def consent_lines(fixture_name: str, strip_comments: bool) -> list[str]:
    hits = []
    root = FIXTURES / fixture_name
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix != ".png"):
        raw = dict(enumerate(path.read_text(encoding="utf-8").splitlines(), start=1))
        view = code_part(path) if strip_comments else raw
        for n, s in view.items():
            normal = re.sub(r"[_\-]", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)).lower()
            if TERMS.search(normal):
                hits.append(f"{path.relative_to(root).as_posix()}:{n}")
    return hits


broken_code = consent_lines("broken_shop", strip_comments=True)
broken_all = consent_lines("broken_shop", strip_comments=False)
clean_code = consent_lines("clean_shop", strip_comments=True)
checked += 4
if broken_code:
    failures.append(f"broken_shop has consent terms outside comments: {broken_code}")
if set(broken_all) - set(broken_code) != {"app/routes.py:18"}:
    failures.append("broken_shop comment trap is not exactly app/routes.py:18")
if len(clean_code) != 18:
    failures.append(f"key says 18 non-comment clean_shop consent lines, found {len(clean_code)}")
evidence = {".env.example:8", "app/routes.py:11", "app/routes.py:29", "app/routes.py:30", "app/routes.py:33", "app/routes.py:44",
            "app/templates/signup.html:14", "app/templates/signup.html:15", "app/templates/signup.html:16",
            "models/user.py:18", "models/user.py:19"}
repeats = {"app/routes.py:9", "app/routes.py:34", "app/routes.py:40", "app/routes.py:41", "app/routes.py:42",
           "models/user.py:15", "models/user.py:28"}
if set(clean_code) != evidence | repeats:
    failures.append(f"consent evidence and repeats don't cover the term lines exactly: {set(clean_code) ^ (evidence | repeats)}")
js_code = consent_lines("clean_shop_js", strip_comments=True)
js_evidence = {"app/api/signup/route.ts:8", "app/api/signup/route.ts:9", "app/api/signup/route.ts:14",
               "components/SignupForm.tsx:6", "components/SignupForm.tsx:7", "db/migrations/001_consents.sql:6"}
checked += 1
if set(js_code) != js_evidence:
    failures.append(f"clean_shop_js consent evidence doesn't cover its term lines exactly: {set(js_code) ^ js_evidence}")

print("=== WARNINGS ===")
print("\n".join(warnings) if warnings else "none")
print("=== FAILURES ===")
print("\n".join(failures) if failures else "none")
print(f"{checked} checks")
sys.exit(1 if failures else 0)
