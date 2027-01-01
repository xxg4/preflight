"""Tests for redact.py: redaction at capture and the second check on the OpenAI payload.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

from pathlib import Path

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS
from scanner.collect import collect_files
from scanner.redact import redact, unredacted


def redacted_lines(repo: Path) -> dict[tuple[str, int], str]:
    """Every collected line that redaction changes, keyed by (source, line)."""
    changed = {}
    for source, text in collect_files(repo).items():
        for number, line in enumerate(text.split("\n"), start=1):
            snippet = line.strip()
            if redact(snippet) != snippet:
                changed[(source, number)] = redact(snippet)
    return changed


def test_redaction_masks_exactly_broken_shops_secrets():
    assert redacted_lines(BROKEN_SHOP) == {
        (".env.example", 3): "SECRET_KEY=[REDACTED]",
        (".env.example", 4): "DATABASE_URL=postgresql://[REDACTED]@broken-shop-db.cx7kq2m9p4ab.eu-west-1.rds.amazonaws.com:5432/shop",
        (".env.example", 7): "MIXPANEL_TOKEN=[REDACTED]",
        ("app/routes.py", 15): (
            's3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"), '
            'aws_access_key_id="[REDACTED]", aws_secret_access_key="[REDACTED]")'
        ),
    }


def test_redaction_touches_only_clean_shops_two_credential_lines():
    # Anything more is over-redaction: evidence erased from a compliant repo.
    assert redacted_lines(CLEAN_SHOP) == {
        (".env.example", 3): "SECRET_KEY=[REDACTED]",
        (".env.example", 5): "DATABASE_URL=postgresql://[REDACTED]@127.0.0.1:5432/shop",
    }


def test_redaction_changes_nothing_in_clean_shop_js():
    # It holds no secret, so any change is over-redaction.
    assert redacted_lines(CLEAN_SHOP_JS) == {}


# Token-shaped inputs are assembled from pieces so secret scanners on the repo don't flag this file.
MASKED = [
    pytest.param('engine = create_engine("mysql://admin:hunter2@db.shop.example/shop")',
                 'engine = create_engine("mysql://[REDACTED]@db.shop.example/shop")', id="url-credentials"),
    pytest.param("REDIS_URL=redis://:s3cr3t@cache.internal:6379/0",
                 "REDIS_URL=redis://[REDACTED]@cache.internal:6379/0", id="url-password-without-user"),
    pytest.param('print("AKIAIOSFODNN7EXAMPLE")', 'print("[REDACTED]")', id="aws-access-key-id"),
    pytest.param("# deploy with " + "gh" + "p_" + "A1b2C3d4" * 5, "# deploy with [REDACTED]", id="github-token"),
    pytest.param('KEYS = ["' + "sk-" + "proj-" + "Ab1Cd2Ef3" * 3 + '"]', 'KEYS = ["[REDACTED]"]', id="openai-key"),
    pytest.param("charge(" + "sk_" + "live_" + "Zx9" * 8 + ")", "charge([REDACTED])", id="stripe-style-key"),
    pytest.param('url = "https://api.shop.example/export?jwt=' + "ey" + "JhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl" + '"',
                 'url = "https://api.shop.example/export?jwt=[REDACTED]"', id="json-web-token"),
    pytest.param('headers = {"Authorization": "Bearer abcDEF123ghiJKL456mnoPQR789"}',
                 'headers = {"Authorization": "Bearer [REDACTED]"}', id="bearer-token"),
    pytest.param('DB_PASSWORD = "hunter2"', 'DB_PASSWORD = "[REDACTED]"', id="quoted-assignment"),
    pytest.param('"client_secret": "abc123def456",', '"client_secret": "[REDACTED]",', id="json-secret"),
    pytest.param('{"X-Api-Key": "k3y-v4lue-123"}', '{"X-Api-Key": "[REDACTED]"}', id="kebab-case-header-name"),
    pytest.param("db_password: hunter2", "db_password: [REDACTED]", id="yaml-unquoted"),
    pytest.param("- POSTGRES_PASSWORD=hunter2", "- POSTGRES_PASSWORD=[REDACTED]", id="compose-environment"),
    pytest.param('db_password: str = "hunter2"', 'db_password: str = "[REDACTED]"', id="annotated-default"),
    pytest.param('os.environ.get("JWT_SECRET", "dev-secret-123")', 'os.environ.get("JWT_SECRET", "[REDACTED]")',
                 id="environment-fallback"),
    pytest.param("Server=db.shop.example;Database=shop;User Id=sa;Password=hunter2;",
                 "Server=db.shop.example;Database=shop;User Id=sa;Password=[REDACTED];", id="connection-string-field"),
    pytest.param("AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https;AccountName=shopdata;"
                 "AccountKey=" + "c2hvcGRhdGEta2V5LWV4YW1wbGU=" + ";EndpointSuffix=core.windows.net",
                 "AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https;AccountName=shopdata;"
                 "AccountKey=[REDACTED];EndpointSuffix=core.windows.net", id="azure-account-key"),
    pytest.param("SENDGRID_KEY=abc123", "SENDGRID_KEY=[REDACTED]", id="env-name-ending-in-key"),
    pytest.param('"x": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"', '"x": "[REDACTED]"', id="generated-looking-string"),
    pytest.param("SIGNUP_EXPORT=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "SIGNUP_EXPORT=[REDACTED]",
                 id="generated-value-under-an-ordinary-name"),
    pytest.param("MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj", "[REDACTED]", id="private-key-body"),
]


@pytest.mark.parametrize("text, expected", MASKED)
def test_secret_is_masked(text, expected):
    assert redact(text) == expected


UNCHANGED = [
    pytest.param("password_hash = db.Column(db.String(128), nullable=False)", id="password-column-is-evidence"),
    pytest.param('SECRET_KEY = os.environ["SECRET_KEY"]', id="environment-lookup"),
    pytest.param('aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),', id="getenv-without-fallback"),
    pytest.param("password: ${DB_PASSWORD}", id="variable-substitution"),
    pytest.param("password = var.db_password", id="terraform-variable"),
    pytest.param("SECRETS_BUCKET=shop-secrets-ksa", id="bucket-name-is-evidence"),
    pytest.param("token_url: https://oauth2.googleapis.com/token", id="url-name"),
    pytest.param('commit = "3f2c9a1b7e4d6f8091a2b3c4d5e6f708192a3b4c"', id="hex-hash"),
    pytest.param('request_id = "550e8400-e29b-41d4-a716-446655440000"', id="uuid"),
    pytest.param('<input type="password" name="password" autocomplete="current-password">', id="password-form-field"),
    pytest.param('bucket = "poetry-shop-signups-2026"', id="bucket-literal"),
    pytest.param("CREDENTIALS_PATH=/run/secrets/gcp.json", id="path-name"),
    pytest.param("class NationalIdVerificationServiceV2Handler:", id="long-camelcase-name"),
    pytest.param("STATIC_ROOT=/srv/app/static/Uploads2026/ProfilePictures", id="mixed-case-path"),
    pytest.param("LOGO=https://cdn.shop.example/assets/logo@2x.png", id="at-sign-in-url-path"),
]


@pytest.mark.parametrize("text", UNCHANGED)
def test_non_secret_is_left_alone(text):
    assert redact(text) == text


def test_redacting_twice_changes_nothing_more():
    once = redact('DATABASE_URL=postgresql://u:p@db.example:5432/x token="abc" AKIAIOSFODNN7EXAMPLE')
    assert redact(once) == once


# ---------------------------------------------------------------------------
# The second check: nothing secret-shaped in what interpret.py sends to OpenAI (C3, E8)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("repo", [BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS], ids=["broken_shop", "clean_shop", "clean_shop_js"])
def test_the_payload_check_passes_every_line_a_finder_could_capture(repo):
    """Every line as a finder stores it, already redacted. A check that fires here would stop the labels on every scan."""
    payload = {source: [redact(line.strip()) for line in text.split("\n")] for source, text in collect_files(repo).items()}

    assert unredacted(payload) == []


@pytest.mark.parametrize("text, expected", MASKED)
def test_the_payload_check_finds_every_kind_of_secret_redact_masks(text, expected):
    """A finder that forgot redact() leaves the raw line in its finding, and the check names that field."""
    payload = {"storage_hints": [{"signal": text, "source": "app/routes.py", "line": 15, "implication": ""}]}

    assert unredacted(payload) == ["storage_hints[0].signal"]


def test_the_payload_check_names_each_place_and_never_the_secret():
    secret = "AKIA" + "IOSFODNN7EXAMPLE"
    payload = {
        "personal_data_fields": [
            {"field": "email", "source": "models/user.py", "line": 10, "snippet": "email = db.Column(db.String(255))"}],
        "storage_hints": [
            {"signal": "AWS_REGION=eu-west-1", "source": ".env.example", "line": 5, "regions": [], "in_kingdom": None},
            {"signal": f'boto3.client("s3", aws_access_key_id="{secret}")', "source": "app/routes.py", "line": 15},
        ],
        "notes": [["fine", f"deploy with {secret}"], True],
        secret: {"inside": "a secret-shaped key hides its value's path too"},
    }

    found = unredacted(payload)

    assert found == ["storage_hints[1].signal", "notes[0][1]", "(a key)"]
    assert secret not in repr(found)


def test_the_payload_check_reads_a_multi_line_string_one_line_at_a_time():
    """redact() works on single lines, as finders capture them, so a prompt is checked line by line."""
    assert unredacted({"system": "Label the findings below.\nSECRET_KEY=hunter2\nReply with JSON."}) == ["system"]
