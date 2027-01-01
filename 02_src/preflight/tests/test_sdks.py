"""Tests for sdks.py.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

import logging

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, logged_paths, write_bytes
from scanner.collect import collect_files
from scanner.sdks import find_third_party_sdks


def test_sdks_in_broken_shop_match_expected():
    # flask, flask-sqlalchemy and psycopg2-binary are frameworks and drivers, not SDKs (E3).
    assert find_third_party_sdks(collect_files(BROKEN_SHOP)) == [
        {"package": "mixpanel", "source": "requirements.txt", "line": 4, "purpose_guess": "analytics",
         "data_leaves_country": ""},
        {"package": "boto3", "source": "requirements.txt", "line": 5, "purpose_guess": "cloud_storage",
         "data_leaves_country": ""},
    ]


def test_sdks_in_clean_shop_are_only_google_cloud_storage():
    # Flask-Login is a local session library, not a third-party auth SDK: reporting it is a false alarm (E3).
    assert find_third_party_sdks(collect_files(CLEAN_SHOP)) == [
        {"package": "google-cloud-storage", "source": "requirements.txt", "line": 5, "purpose_guess": "cloud_storage",
         "data_leaves_country": ""},
    ]


def test_sdks_in_clean_shop_js_are_none():
    # next, pg, react and react-dom are a framework, a database driver and UI libraries, not SDKs (E3).
    assert find_third_party_sdks(collect_files(CLEAN_SHOP_JS)) == []


MANIFEST_CASES = [
    pytest.param("requirements.txt", '''\
-r base.txt
--index-url https://pypi.org/simple
Flask-Login==0.6.3
boto3[crt]>=1.34 ; python_version >= "3.11"  # S3
Stripe==9.0.0
sentry_sdk>=2
posthog  # analytics
git+https://github.com/mixpanel/mixpanel-python#egg=mixpanel
twilio @ https://files.example/twilio-9.0.tar.gz
''', [("boto3", 4, "cloud_storage"), ("stripe", 5, "payments"), ("sentry-sdk", 6, "unknown"),
      ("posthog", 7, "analytics"), ("twilio", 9, "communications")], id="requirements-txt"),
    pytest.param("pyproject.toml", '''\
[project]
name = "shop"
classifiers = [
    "Framework :: Flask",
]
dependencies = [
    "flask>=3",
    "Stripe>=9",  # payments
    # "mixpanel",
]

[project.optional-dependencies]
analytics = ["posthog>=3"]
test = ["moto[s3]>=5", "openai>=1"]

[dependency-groups]
tests = ["sentry-sdk"]
dev = ["resend>=2"]

[tool.uv]
dev-dependencies = ["twilio"]
''', [("stripe", 8, "payments"), ("posthog", 13, "analytics"), ("resend", 18, "communications"),
      ("twilio", 21, "communications")], id="pyproject-standard-tables"),
    pytest.param("pyproject.toml", '''\
[tool.poetry.dependencies]
python = "^3.11"
Flask-Login = "^0.6"
boto3 = { version = "^1.34", extras = ["crt"] }
"twilio" = "^9"

[tool.poetry.group.test.dependencies]
sendgrid = "^6"

[tool.poetry.group.monitoring.dependencies]
sentry_sdk = "^2"
''', [("boto3", 4, "cloud_storage"), ("twilio", 5, "communications"), ("sentry-sdk", 11, "unknown")],
        id="pyproject-poetry"),
    pytest.param("Pipfile", '''\
[[source]]
url = "https://pypi.org/simple"
name = "pypi"

[packages]
mixpanel = "*"
flask-login = "*"

[dev-packages]
stripe = "*"

[test]
twilio = "*"
''', [("mixpanel", 6, "analytics"), ("stripe", 10, "payments")], id="pipfile"),
    pytest.param("apps/web/package.json", '''\
{
  "name": "shop-web",
  "scripts": {"stripe": "node scripts/stripe.js"},
  "dependencies": {
    "@stripe/stripe-js": "^4.0.0",
    "next": "14.2.3",
    "next-auth": "^4.24.0",
    "mixpanel-browser": "^2.50.0"
  },
  "devDependencies": {"@sentry/react": "^8.0.0", "jest": "^29.7.0"},
  "jest": {"testEnvironment": "node", "globals": {"openai": true}}
}
''', [("@stripe/stripe-js", 5, "payments"), ("mixpanel-browser", 8, "analytics"), ("@sentry/react", 10, "unknown")],
        id="package-json"),
    pytest.param("package.json", '{"name":"shop","dependencies":{"stripe":"^14.0.0","twilio":"^5.0.0"}}\n',
                 [("stripe", 1, "payments"), ("twilio", 1, "communications")], id="package-json-on-one-line"),
    pytest.param("package.json", '{"dependencies": {"bad\\q": "1", "stripe": "^14.0.0"}}\n',
                 [("stripe", 1, "payments")], id="malformed-package-json-doesnt-stop-the-scan"),
    pytest.param("mobile/package.json", '''\
{
  "dependencies": {
    "moyasar": "*",
    "react-native-moyasar-sdk": "*",
    "@tap-payments/checkout-v2": "*",
    "tabby-react-native-sdk": "*",
    "tamara-sdk": "*",
    "paytabs_pt2": "*",
    "myfatoorah-javascript": "*",
    "@geideasdk/payment-sdk-react-native": "*",
    "@telrsdk/rn-telr-sdk": "*",
    "@network-international/react-native-ngenius": "*",
    "react-native-hyperpay-sdk": "*",
    "tabby-web-sdk": "*",
    "hyperpay": "*",
    "paytabs": "*",
    "unifonic-next-gen-lib": "*"
  }
}
''', [(name, line, "payments") for line, name in enumerate((
        "moyasar", "react-native-moyasar-sdk", "@tap-payments/checkout-v2", "tabby-react-native-sdk", "tamara-sdk",
        "paytabs_pt2", "myfatoorah-javascript", "@geideasdk/payment-sdk-react-native", "@telrsdk/rn-telr-sdk",
        "@network-international/react-native-ngenius",
    ), start=3)], id="saudi-and-gulf-vendor-sdks-but-not-community-packages"),
    pytest.param("setup.py", '''\
from setuptools import find_packages, setup

EXTRAS = {
    "analytics": ["posthog>=3"],
    "test": ["openai"],
}
REQUIREMENTS = [
    "Flask>=3",
    "stripe>=9",
]

setup(
    name="shop",
    packages=find_packages(),
    install_requires=REQUIREMENTS + ["mixpanel"],
    extras_require=EXTRAS,
    tests_require=["twilio"],
)
''', [("posthog", 4, "analytics"), ("stripe", 9, "payments"), ("mixpanel", 15, "analytics")], id="setup-py"),
    pytest.param("setup.cfg", '''\
[metadata]
name = shop

[options]
install_requires =
    Flask>=3
    moyasar>=0.6
# pinned for the PCI audit
    sentry-sdk>=2 ; python_version >= "3.11"
tests_require = twilio

[options.extras_require]
analytics = posthog; amplitude-analytics
test =
    openai
''', [("moyasar", 7, "payments"), ("sentry-sdk", 9, "unknown"), ("posthog", 13, "analytics"),
      ("amplitude-analytics", 13, "analytics")], id="setup-cfg"),
]


@pytest.mark.parametrize("rel, text, expected", MANIFEST_CASES)
def test_sdks_from_each_manifest(tmp_path, rel, text, expected):
    write_bytes(tmp_path, rel, text.encode("utf-8"))
    sdks = find_third_party_sdks(collect_files(tmp_path))
    assert [(sdk["package"], sdk["line"], sdk["purpose_guess"]) for sdk in sdks] == expected
    assert {(sdk["source"], sdk["data_leaves_country"]) for sdk in sdks} <= {(rel, "")}


def test_requirements_folder_is_read_and_test_only_requirement_files_are_skipped(tmp_path, caplog):
    write_bytes(tmp_path, "requirements/base.txt", b"mixpanel>=4.10\n")
    write_bytes(tmp_path, "requirements/test.txt", b"openai>=1\n")
    write_bytes(tmp_path, "requirements-test.txt", b"resend\n")
    write_bytes(tmp_path, "test-requirements.txt", b"sendgrid\n")
    write_bytes(tmp_path, "dev-requirements.txt", b"stripe\n")
    write_bytes(tmp_path, "requirements-latest.txt", b"posthog\n")
    write_bytes(tmp_path, "docs/setup.md", b"pip install twilio\n")
    with caplog.at_level(logging.DEBUG, logger="scanner.sdks"):
        sdks = find_third_party_sdks(collect_files(tmp_path))
    assert [(sdk["source"], sdk["package"]) for sdk in sdks] == [
        ("dev-requirements.txt", "stripe"), ("requirements-latest.txt", "posthog"), ("requirements/base.txt", "mixpanel"),
    ]
    assert {"requirements/test.txt", "requirements-test.txt", "test-requirements.txt"} <= logged_paths(caplog, logging.DEBUG)


def test_manifests_in_test_code_are_skipped_and_logged(tmp_path, caplog):
    write_bytes(tmp_path, "tests/fixtures/package.json", b'{"dependencies": {"stripe": "^14.0.0"}}\n')
    write_bytes(tmp_path, "e2e/requirements.txt", b"openai>=1\n")
    write_bytes(tmp_path, "requirements.txt", b"twilio\n")
    with caplog.at_level(logging.DEBUG, logger="scanner.sdks"):
        sdks = find_third_party_sdks(collect_files(tmp_path))
    assert [(sdk["source"], sdk["package"]) for sdk in sdks] == [("requirements.txt", "twilio")]
    assert {"tests/fixtures/package.json", "e2e/requirements.txt"} <= logged_paths(caplog, logging.DEBUG)


def test_test_only_groups_in_manifests_are_logged(tmp_path, caplog):
    write_bytes(tmp_path, "pyproject.toml", b'[tool.poetry.group.test.dependencies]\nsendgrid = "^6"\n')
    with caplog.at_level(logging.DEBUG, logger="scanner.sdks"):
        assert find_third_party_sdks(collect_files(tmp_path)) == []
    assert "pyproject.toml" in logged_paths(caplog, logging.DEBUG)


def test_purpose_guess_source_is_logged_not_added_to_the_output(caplog):
    with caplog.at_level(logging.DEBUG, logger="scanner.sdks"):
        sdks = find_third_party_sdks(collect_files(BROKEN_SHOP))
    assert all(set(sdk) == {"package", "source", "line", "purpose_guess", "data_leaves_country"} for sdk in sdks)
    assert [record.getMessage() for record in caplog.records if "package dictionary" in record.getMessage()] == [
        "requirements.txt:4: mixpanel purpose_guess 'analytics' from the package dictionary",
        "requirements.txt:5: boto3 purpose_guess 'cloud_storage' from the package dictionary",
    ]


def test_an_unknown_purpose_is_the_dictionarys_final_answer(tmp_path, caplog):
    """A listed service outside the five purposes (E3). Nothing upgrades it, the LLM included."""
    write_bytes(tmp_path, "requirements.txt", b"openai>=1\n")
    with caplog.at_level(logging.DEBUG, logger="scanner.sdks"):
        sdks = find_third_party_sdks(collect_files(tmp_path))
    assert [(sdk["package"], sdk["purpose_guess"]) for sdk in sdks] == [("openai", "unknown")]
    assert "requirements.txt:1: openai purpose_guess 'unknown' from the package dictionary" in [
        record.getMessage() for record in caplog.records
    ]


def test_setup_py_that_isnt_python_3_is_warned_about(tmp_path, caplog):
    # A Python 2 setup.py can't be parsed, so its dependencies are unknown; say so instead of reporting nothing silently.
    write_bytes(tmp_path, "setup.py", b'print "building"\nsetup(install_requires=["stripe"])\n')
    with caplog.at_level(logging.WARNING, logger="scanner.sdks"):
        assert find_third_party_sdks(collect_files(tmp_path)) == []
    assert "setup.py" in logged_paths(caplog, logging.WARNING)


def test_manifest_line_with_replacement_character_is_warned_about(tmp_path, caplog):
    # A stray byte inside "stripe" hides the package, so this line can't be matched; say so.
    write_bytes(tmp_path, "requirements.txt", b"mixpanel\nstri\xffpe\n")
    with caplog.at_level(logging.WARNING, logger="scanner.sdks"):
        sdks = find_third_party_sdks(collect_files(tmp_path))
    assert [(sdk["package"], sdk["line"]) for sdk in sdks] == [("mixpanel", 1)]
    assert any(
        record.name == "scanner.sdks" and record.levelno == logging.WARNING
        and getattr(record, "path", None) == "requirements.txt" and getattr(record, "line", None) == 2
        for record in caplog.records
    )
