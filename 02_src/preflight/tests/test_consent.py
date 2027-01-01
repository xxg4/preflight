"""Tests for consent.py.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

import logging

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, logged_paths, write_bytes
from scanner.collect import collect_files
from scanner.consent import find_consent_signals, reads

SEARCHED_FOR = [
    "consent", "opt_in", "agree", "tos_accepted", "privacy_policy", "terms",
    "أوافق", "سياسة الخصوصية", "الشروط والأحكام", "شروط وأحكام", "شروط الاستخدام",
]


def test_consent_in_broken_shop_matches_expected():
    # The only consent words are in the TODO comment on app/routes.py:18, and a comment is evidence of absence (E5).
    assert find_consent_signals(collect_files(BROKEN_SHOP)) == {"found": False, "evidence": [], "searched_for": SEARCHED_FOR}


def test_consent_in_clean_shop_matches_expected():
    # Not evidence: the comment on requirements.txt:5 (E5), the import on app/routes.py:9, the reads of the record on
    # app/routes.py:34 and 40-42, and the relationships on models/user.py:15 and 28.
    assert find_consent_signals(collect_files(CLEAN_SHOP)) == {
        "found": True,
        "evidence": [
            {"signal": "GCS_BUCKET=clean-shop-consent-receipts", "source": ".env.example", "line": 8, "kind": "storage"},
            {"signal": 'PRIVACY_POLICY_VERSION = "2026-09-01"', "source": "app/routes.py", "line": 11,
             "kind": "policy_doc"},
            {"signal": 'if data.get("consent") not in (True, "true", "yes"):', "source": "app/routes.py", "line": 29,
             "kind": "server_check"},
            {"signal": 'return jsonify(error="consent to the privacy policy is required"), 400', "source": "app/routes.py",
             "line": 30, "kind": "server_check"},
            {"signal": 'consent = Consent(purpose="account", policy_version=PRIVACY_POLICY_VERSION, granted=True)',
             "source": "app/routes.py", "line": 33, "kind": "storage"},
            {"signal": 'blob = gcs.bucket(os.environ["GCS_BUCKET"]).blob(f"consent-receipts/{user.id}.json")',
             "source": "app/routes.py", "line": 44, "kind": "storage"},
            {"signal": '<input type="checkbox" name="consent" value="yes" required>', "source": "app/templates/signup.html",
             "line": 14, "kind": "ui_prompt"},
            {"signal": ('I agree to the <a href="/privacy">Privacy Policy</a> and consent to Clean Shop processing my email '
                        'address to run my account.'), "source": "app/templates/signup.html", "line": 15, "kind": "ui_prompt"},
            {"signal": '<span lang="ar" dir="rtl">أوافق على سياسة الخصوصية وعلى معالجة بريدي الإلكتروني لإدارة حسابي.</span>',
             "source": "app/templates/signup.html", "line": 16, "kind": "ui_prompt"},
            {"signal": "class Consent(db.Model):", "source": "models/user.py", "line": 18, "kind": "storage"},
            {"signal": '__tablename__ = "consents"', "source": "models/user.py", "line": 19, "kind": "storage"},
        ],
        "searched_for": SEARCHED_FOR,
    }


def test_consent_in_clean_shop_js_matches_expected():
    # The route's check is found outside Python. The consents table and the insert into it are other, not storage:
    # outside Python, storage comes only from storage-named values (EXPECTED.md, Known limits).
    assert find_consent_signals(collect_files(CLEAN_SHOP_JS)) == {
        "found": True,
        "evidence": [
            {"signal": 'if (!form.get("consent")) {', "source": "app/api/signup/route.ts", "line": 8, "kind": "server_check"},
            {"signal": 'return NextResponse.json({ error: "Consent to the privacy policy is required" }, { status: 400 });',
             "source": "app/api/signup/route.ts", "line": 9, "kind": "server_check"},
            {"signal": '"INSERT INTO consents (user_id, purpose, policy_version) VALUES ($1, \'account\', \'2026-09-01\')",',
             "source": "app/api/signup/route.ts", "line": 14, "kind": "other"},
            {"signal": '<input type="checkbox" name="consent" required />', "source": "components/SignupForm.tsx",
             "line": 6, "kind": "ui_prompt"},
            {"signal": 'I agree to the <a href="/privacy">Privacy Policy</a>', "source": "components/SignupForm.tsx",
             "line": 7, "kind": "ui_prompt"},
            {"signal": "CREATE TABLE consents (", "source": "db/migrations/001_consents.sql", "line": 6, "kind": "other"},
        ],
        "searched_for": SEARCHED_FOR,
    }


def test_clean_shop_lines_that_only_repeat_consent_code_are_logged_with_their_rule(caplog):
    with caplog.at_level(logging.DEBUG, logger="scanner.consent"):
        find_consent_signals(collect_files(CLEAN_SHOP))
    assert [record.getMessage() for record in caplog.records if "so not evidence" in record.getMessage()] == [
        "app/routes.py:9: consent words only in an import, so not evidence",
        "app/routes.py:34: consent words only in a read of an existing record, so not evidence",
        "app/routes.py:40: consent words only in a read of an existing record, so not evidence",
        "app/routes.py:41: consent words only in a read of an existing record, so not evidence",
        "app/routes.py:42: consent words only in a read of an existing record, so not evidence",
        "models/user.py:15: consent words only in an ORM link, so not evidence",
        "models/user.py:28: consent words only in an ORM link, so not evidence",
    ]


def test_searched_for_is_filled_when_nothing_is_found(tmp_path):
    # Absence is a finding (C6): a repo with nothing to find, or no files at all, still says what was looked for.
    write_bytes(tmp_path, "app.py", b"print('hello')\n")
    assert find_consent_signals(collect_files(tmp_path)) == {"found": False, "evidence": [], "searched_for": SEARCHED_FOR}
    assert find_consent_signals({}) == {"found": False, "evidence": [], "searched_for": SEARCHED_FOR}


def evidence_in(tmp_path, files: dict[str, str]) -> tuple[bool, list[tuple[str, int, str]]]:
    for rel, text in files.items():
        write_bytes(tmp_path, rel, text.encode("utf-8"))
    signals = find_consent_signals(collect_files(tmp_path))
    return signals["found"], [(item["source"], item["line"], item["kind"]) for item in signals["evidence"]]


COMMENT_CASES = [
    pytest.param({"app/signup.py": '''\
\'\'\'Signup handlers. TODO: ask for consent before launch.\'\'\'
# TODO: add a privacy policy and terms page
import os


def signup(data):
    """Consent is checked by the gateway."""
    marker = "#consent"  # the privacy policy anchor
    return marker
'''}, [("app/signup.py", 8, "other")], id="python-comments-and-docstrings"),
    pytest.param({
        ".env": (
            "# CONSENT_WEBHOOK_URL=https://hooks.shop.sa/consent\n"
            "RECEIPTS_URL=https://shop.sa/receipts#consent\n"
            "PAYMENTS_BUCKET=shop-payments  # consent receipts moved to GCS\n"
        ),
        "config/app.yaml": 'signup:\n  prompt: "tick the box # consent"  # terms v2\n',
    }, [(".env", 2, "other"), ("config/app.yaml", 2, "other")], id="hash-comments-in-config"),
    pytest.param({"web/signup.js": '''\
// TODO: ask for consent
const policy = "https://shop.sa/terms";
/* agreed to
   the terms */
const ok = true; /* consent */ const optIn = false;
'''}, [("web/signup.js", 2, "policy_doc"), ("web/signup.js", 5, "other")], id="javascript-comments"),
    pytest.param({"templates/signup.html": '''\
<!-- consent checkbox removed
     until legal signs off -->
{# TODO: add "I agree"
   and the terms link #}
<form method="post">
  <input type="checkbox" name="opt_in"> <!-- consent -->
</form>
'''}, [("templates/signup.html", 6, "ui_prompt")], id="html-and-jinja-comments"),
    pytest.param({"db/001_consents.sql": '''\
-- consent records, see the privacy policy
CREATE TABLE consents (
  id serial PRIMARY KEY /* terms version */
);
'''}, [("db/001_consents.sql", 2, "other")], id="sql-comments"),
    pytest.param({"legacy/signup.py": 'print "consent required"\nprint "ok"  # the terms\n'},
                 [("legacy/signup.py", 1, "other")], id="python-2-file-read-line-by-line"),
]


@pytest.mark.parametrize("files, expected", COMMENT_CASES)
def test_comments_are_never_consent_evidence(tmp_path, files, expected):
    assert evidence_in(tmp_path, files) == (bool(expected), expected)


def test_python_file_that_cant_be_parsed_is_warned_about(tmp_path, caplog):
    # Without ast, reads and imports can't be told apart, so every non-comment consent line counts; say so.
    write_bytes(tmp_path, "legacy/signup.py", b'print "consent required"\n')
    with caplog.at_level(logging.WARNING, logger="scanner.consent"):
        find_consent_signals(collect_files(tmp_path))
    assert "legacy/signup.py" in logged_paths(caplog, logging.WARNING)


SKIP_CASES = [
    pytest.param({"models.py": '''\
from app import db
from consent.records import ConsentRecord


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    consents = db.relationship("ConsentRecord", backref="user")
    version_id = db.Column(db.Integer, db.ForeignKey("consent_versions.id"))
'''}, [], id="python-import-relationship-and-foreign-key"),
    pytest.param({"services.py": '''\
def receipt(user):
    print(f"receipt for {user.consent.purpose}")
    return {"purpose": user.consent.purpose, "at": user.consent.recorded_at}


def check(user):
    if not user.consented_at:
        raise PermissionError("no record")
    return user.consented_at
'''}, [("services.py", 7, "server_check")], id="python-reads-skipped-unless-in-a-condition"),
    pytest.param({"web/app.js": '''\
import ConsentBanner from "./ConsentBanner";
const { agreeToTerms } = require("./consent");
export { TermsLink } from "./TermsLink";
'''}, [], id="javascript-imports"),
]


@pytest.mark.parametrize("files, expected", SKIP_CASES)
def test_lines_that_only_repeat_consent_code_are_skipped(tmp_path, files, expected):
    assert evidence_in(tmp_path, files) == (bool(expected), expected)


KIND_CASES = [
    pytest.param({"templates/signup.html": '''\
<form action="/signup" method="post">
  <label for="terms">
    I have read the Terms of Service
  </label>
  <input id="terms" type="checkbox" name="terms" required>
</form>
<footer><a href="/privacy-policy">Privacy Policy</a> · <a href="/terms">Terms</a></footer>
'''}, [("templates/signup.html", 2, "ui_prompt"), ("templates/signup.html", 3, "ui_prompt"),
       ("templates/signup.html", 5, "ui_prompt"), ("templates/signup.html", 7, "policy_doc")],
        id="template-form-is-ui-prompt-footer-link-is-policy-doc"),
    pytest.param({"web/Signup.jsx": '''\
export function Signup() {
  const [agreed, setAgreed] = useState(false);
  return (
    <div>
      <Checkbox onChange={setChecked} label="Accept the Terms" />
      <p>Read https://shop.sa/terms first</p>
    </div>
  );
}
'''}, [("web/Signup.jsx", 2, "ui_prompt"), ("web/Signup.jsx", 5, "ui_prompt"), ("web/Signup.jsx", 6, "policy_doc")],
        id="component-lines"),
    pytest.param({"app/checks.py": '''\
from flask import abort


@consent_required
def export(user, form):
    assert user.tos_accepted
    if form.get("opt_in"):
        return "subscribed"
    else:
        return "please opt in to receive offers"


def reject(user):
    allowed = user.consent_status in ("granted",)
    assert allowed, "accept the terms first"
    if not allowed:
        abort(400, "consent is missing")
    raise ConsentRequired(user.id)
'''}, [("app/checks.py", line, "server_check") for line in (4, 6, 7, 10, 14, 15, 17, 18)], id="server-checks"),
    pytest.param({
        ".env": "CONSENT_BUCKET=shop-receipts-ksa\n",
        "app/signup.py": '''\
import boto3
from models.consent import TermsAcceptance

RECEIPTS_BUCKET = "consent-receipts"


def record(user, s3):
    db.session.add(TermsAcceptance(user_id=user.id, version="3"))
    s3.put_object(Bucket=RECEIPTS_BUCKET, Key="receipts/terms.json", Body=b"{}")
    receipts.upload_consent_receipt(user)
    sign_upload(Bucket="consent-receipts")
    if not db.session.get(TermsAcceptance, user.id): db.session.add(TermsAcceptance(user_id=user.id))
    db.session.add(User(email=user.email, tos_accepted=True))
''',
        "deploy/app.yaml": "storage:\n  bucket: consent-receipts-ksa\n",
        "migrations/versions/0002_consents.py": '''\
import sqlalchemy as sa
from alembic import op


def upgrade():
    op.create_table(
        "consents",
        sa.Column("id", sa.Integer, primary_key=True),
    )
    op.add_column("users", sa.Column("marketing_opt_in", sa.Boolean()))
''',
        "models/consent.py": '''\
from app import db


class User(db.Model):
    __tablename__ = "users"
    tos_accepted_at = db.Column(db.DateTime)


class TermsAcceptance(Base):
    version: Mapped[str]


class MarketingOptIn(ShopBase):
    __tablename__ = "marketing_opt_ins"


class ConsentLog(ShopBase):
    granted = Column(Boolean)
''',
    }, [(".env", 1, "storage"), ("app/signup.py", 4, "storage"), ("app/signup.py", 8, "storage"),
        ("app/signup.py", 9, "storage"), ("app/signup.py", 10, "other"), ("app/signup.py", 11, "storage"),
        ("app/signup.py", 12, "storage"), ("app/signup.py", 13, "storage"), ("deploy/app.yaml", 2, "storage"),
        ("migrations/versions/0002_consents.py", 7, "storage"), ("migrations/versions/0002_consents.py", 10, "storage"),
        ("models/consent.py", 6, "storage"), ("models/consent.py", 9, "storage"), ("models/consent.py", 13, "storage"),
        ("models/consent.py", 17, "storage")], id="storage"),
    pytest.param({
        "app/schemas.py": "from pydantic import BaseModel\n\n\nclass SignupIn(BaseModel):\n    email: str\n    consent: bool\n",
        "app/views.py": '''\
PRIVACY_POLICY_URL = "https://shop.sa/privacy"
BANNER = """
Read our privacy policy.
"""


def page(name):
    if name == "legal":
        return render_template("terms.html")
    return render_template("home.html")


def withdraw_consent(user):
    user.active = False


def signup(email, agreed_to_terms=False):
    return email
''',
        "locales/en.json": '{\n  "consent_label": "I agree to share my email",\n  "footer": "Terms of Service"\n}\n',
        "requirements.txt": "django-cookie-consent==0.5  # banner\n",
    }, [("app/schemas.py", 6, "other"), ("app/views.py", 1, "policy_doc"), ("app/views.py", 3, "policy_doc"),
        ("app/views.py", 9, "policy_doc"), ("app/views.py", 13, "other"), ("app/views.py", 17, "other"),
        ("locales/en.json", 2, "other"), ("locales/en.json", 3, "policy_doc"), ("requirements.txt", 1, "other")],
        id="policy-doc-and-other"),
]


@pytest.mark.parametrize("files, expected", KIND_CASES)
def test_each_evidence_line_is_labelled_with_its_kind(tmp_path, files, expected):
    assert evidence_in(tmp_path, files) == (bool(expected), expected)


JAVASCRIPT_CHECK_CASES = [
    pytest.param({
        "app/actions.ts": '''\
export async function signup(formData: FormData) {
  if (formData.get("consent") !== "on") {
    return { error: "Consent is required" };
  }
}
''',
        "app/api/consent/route.ts": '''\
export async function POST(request: Request) {
  const body = await request.json();
  if (!body.consent) {
    return NextResponse.json({ error: "Consent is required" }, { status: 400 });
  }
  if (body.marketingOptIn !== true) throw new Error("opt-in required");
  return NextResponse.json({ ok: true });
}
''',
    }, [("app/actions.ts", 2, "server_check"), ("app/actions.ts", 3, "server_check"),
        ("app/api/consent/route.ts", 3, "server_check"), ("app/api/consent/route.ts", 4, "server_check"),
        ("app/api/consent/route.ts", 6, "server_check")], id="next-route-and-server-action"),
    pytest.param({"server/signup.js": '''\
router.post("/signup", (req, res) => {
  if (req.body.agreedToTerms == null)
    return res.redirect("/signup?missing=terms");
  if (!req.body.consent) {
    logger.warn("signup without consent");
    res.status(400).json({ message: "Consent is required" });
    return;
  }
  res.status(201).end();
});
'''}, [("server/signup.js", 2, "server_check"), ("server/signup.js", 3, "server_check"),
       ("server/signup.js", 4, "server_check"), ("server/signup.js", 5, "other"), ("server/signup.js", 6, "server_check")],
        id="express-handler"),
    pytest.param({
        "app/signup.php": "<?php\nif (!$request->consent) { throw new ConsentException(); }\n",
        "components/Signup.tsx": '''\
export function Signup({ consent }: { consent: boolean }) {
  if (!consent) throw new Error("consent required");
  return <p>Thanks</p>;
}
''',
        "lib/submit.ts": '''\
export function submit(form: HTMLFormElement, email: string) {
  if (!form.consent.checked) {
    alert("Please tick the consent box");
    return;
  }
  if (form.consent.checked) throw new Error("unexpected");
  if (!process.env.CONSENT_API_KEY) throw new Error("CONSENT_API_KEY is not set");
  if (!email) return res.status(400).json({ error: "consent and email are required" });
  if (!form.consent.checked &&
    !email) throw new Error("consent required");
}
''',
    }, [("app/signup.php", 2, "other"), ("components/Signup.tsx", 1, "ui_prompt"), ("components/Signup.tsx", 2, "ui_prompt"),
        ("lib/submit.ts", 2, "other"), ("lib/submit.ts", 3, "other"), ("lib/submit.ts", 6, "other"),
        ("lib/submit.ts", 7, "other"), ("lib/submit.ts", 8, "other"), ("lib/submit.ts", 9, "other"),
        ("lib/submit.ts", 10, "other")],
        id="browser-return-positive-environment-and-split-conditions-components-and-other-languages-are-not"),
]


@pytest.mark.parametrize("files, expected", JAVASCRIPT_CHECK_CASES)
def test_javascript_check_that_rejects_missing_consent_is_a_server_check(tmp_path, files, expected):
    assert evidence_in(tmp_path, files) == (bool(expected), expected)


MATCHING_CASES = [
    pytest.param({"app/flags.py": '''\
tosAccepted = True
TOS_ACCEPTED = True
optIn = "opt-in"
consented = agreed = False
consensus = disagree = termsheet = None
'''}, [("app/flags.py", line, "other") for line in (1, 2, 3, 4)], id="spellings-endings-and-whole-words"),
    pytest.param({"templates/ar/signup.html": '''\
<p>وأوافق على الشروط والأحكام</p>
<p>اوافق على سياسه الخصوصيه</p>
<button>موافق</button>
<p>بانتظار الموافقة</p>
<a href="/shurut">شروط وأحكام الاستخدام</a>
'''}, [("templates/ar/signup.html", 1, "ui_prompt"), ("templates/ar/signup.html", 2, "ui_prompt"),
       ("templates/ar/signup.html", 5, "policy_doc")], id="arabic-prefixes-and-spellings-but-not-ok-or-approval"),
]


@pytest.mark.parametrize("files, expected", MATCHING_CASES)
def test_terms_match_across_spellings(tmp_path, files, expected):
    assert evidence_in(tmp_path, files) == (bool(expected), expected)


def test_policy_page_is_reported_once_at_its_first_consent_line(tmp_path, caplog):
    # A privacy policy page is one fact, not forty. A component named Terms can be the checkbox, so it isn't collapsed.
    files = {
        "templates/legal/terms/index.html": "<h1>Shop</h1>\n<p>By using the shop you agree to these terms.</p>\n<p>Terms change yearly.</p>\n",
        "templates/privacy.html": (
            "<h1>Privacy Policy</h1>\n<p>We ask for your consent before processing.</p>\n"
            "<p>You can withdraw consent at any time.</p>\n"
        ),
        "web/Terms.jsx": (
            'export const Terms = () => <label><input type="checkbox" name="terms" /> I accept the terms</label>;\n'
            'export const note = "terms apply";\n'
        ),
    }
    with caplog.at_level(logging.DEBUG, logger="scanner.consent"):
        result = evidence_in(tmp_path, files)
    assert result == (True, [
        ("templates/legal/terms/index.html", 2, "policy_doc"), ("templates/privacy.html", 1, "policy_doc"),
        ("web/Terms.jsx", 1, "ui_prompt"), ("web/Terms.jsx", 2, "policy_doc"),
    ])
    assert [record.getMessage() for record in caplog.records if "policy page" in record.getMessage()] == [
        "templates/legal/terms/index.html:3: consent words on a policy page, which is reported once, at line 2",
        "templates/privacy.html:2: consent words on a policy page, which is reported once, at line 1",
        "templates/privacy.html:3: consent words on a policy page, which is reported once, at line 1",
    ]


def test_legal_documentation_and_test_files_are_skipped_and_logged(tmp_path, caplog):
    files = {
        "LICENSE": "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION\nUnless required by applicable law or agreed to in writing\n",
        "LICENSE-MIT": "Permission is granted, subject to the terms below\n",
        "NOTICE": "This product includes software under the terms of the MIT license\n",
        "README.md": "TODO: add a consent step to signup\n",
        "docs/notes.txt": "Users agree to the privacy policy\n",
        "tests/test_signup.py": 'client.post("/signup", data={"consent": "yes"})\n',
        "web/signup.spec.ts": 'expect(screen.getByLabelText("I agree")).toBeChecked();\n',
        "app/notice.py": 'CONSENT_NOTICE = "shown at signup"\n',
        "requirements.txt": "django-cookie-consent==0.5\n",
        "requirements/base.txt": "django-cookie-consent\n",
    }
    with caplog.at_level(logging.DEBUG, logger="scanner.consent"):
        result = evidence_in(tmp_path, files)
    assert result == (True, [("app/notice.py", 1, "other"), ("requirements.txt", 1, "other"),
                             ("requirements/base.txt", 1, "other")])
    assert {"LICENSE", "LICENSE-MIT", "NOTICE", "README.md", "docs/notes.txt", "tests/test_signup.py",
            "web/signup.spec.ts"} <= logged_paths(caplog, logging.DEBUG)


@pytest.mark.parametrize("source, read", [
    ("app/routes.py", True), ("app.db", True), ("requirements.txt", True), ("requirements/base.txt", True),
    ("LICENSE", False), ("LICENSE-MIT", False), ("README.md", False), ("docs/notes.txt", False),
    ("tests/test_signup.py", False), ("web/signup.spec.ts", False),
])
def test_reads_says_for_any_path_whether_this_finder_would_read_it(source, read):
    """E10 asks this about a file the collector couldn't read, so it must be the finder's own rule, not a copy."""
    assert reads(source) is read


def test_signal_is_redacted_at_capture(tmp_path):
    write_bytes(tmp_path, ".env", b"CONSENT_WEBHOOK_SECRET=wh-consent-2f9a1c\n")
    assert find_consent_signals(collect_files(tmp_path))["evidence"] == [
        {"signal": "CONSENT_WEBHOOK_SECRET=[REDACTED]", "source": ".env", "line": 1, "kind": "other"},
    ]


def test_consent_line_with_replacement_character_is_warned_about(tmp_path, caplog):
    # A stray byte inside OPT_IN hides the term, so this line can't be reported; say so.
    write_bytes(tmp_path, ".env", b"CONSENT=yes\nOPT_I\xffN=true\n")
    with caplog.at_level(logging.WARNING, logger="scanner.consent"):
        assert evidence_in(tmp_path, {}) == (True, [(".env", 1, "other")])
    assert any(
        record.name == "scanner.consent" and record.levelno == logging.WARNING
        and getattr(record, "path", None) == ".env" and getattr(record, "line", None) == 2
        for record in caplog.records
    )
