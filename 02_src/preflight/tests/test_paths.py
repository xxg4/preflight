"""Tests for paths.py, the path rules storage.py and sdks.py share.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

import pytest

from scanner.paths import is_test_file

TEST_CODE = [
    "tests/test_upload.py",
    "api/tests/fixtures/requirements.txt",
    "test/storage_test.py",
    "web/src/__tests__/upload.js",
    "web/src/__mocks__/aws-sdk.js",
    "spec/models/user_spec.rb",
    "internal/store/testdata/prod.env",
    "e2e/checkout.cy.js",
    "cypress/fixtures/users.json",
    "Tests/Shop/UploadTests.py",
    "app/conftest.py",
    "app/test_storage.py",
    "app/Test_Upload.py",
    "app/storage_test.py",
    "web/upload.test.ts",
    "web/Upload.spec.jsx",
    "internal/store/store_test.go",
]

NOT_TEST_CODE = [
    "app/latest.py",
    "contest/models.py",
    "attestation/service.py",
    "config/testimonials.yaml",
    "requirements.txt",
    "requirements-dev.txt",
    "k8s/overlays/production/kustomization.yaml",
    "infra/main.tf",
    ".env.test.example",
    "docs/openapi.spec.yaml",
]


@pytest.mark.parametrize("source", TEST_CODE)
def test_test_code_is_recognised(source):
    assert is_test_file(source)


@pytest.mark.parametrize("source", NOT_TEST_CODE)
def test_application_code_is_not_test_code(source):
    assert not is_test_file(source)


@pytest.mark.parametrize("source, documentation", [
    ("README.md", True), ("docs/deploy.md", True), ("docs/index.rst", True), ("guide.adoc", True),
    ("CHANGES.markdown", True), ("NOTES.txt", True), ("LICENSE", True), ("LICENSE-MIT", True), ("COPYING", True),
    ("requirements.txt", False), ("requirements/base.txt", False), (".env.example", False), ("config.yaml", False),
    ("app/license.py", False), ("docs/conf.py", False),
])
def test_documentation_is_one_rule_that_consent_and_storage_share(source, documentation):
    """Prose about the code, never the code or its configuration (E5 and E6)."""
    from scanner.paths import is_documentation

    assert is_documentation(source) is documentation


@pytest.mark.parametrize("source, markup", [
    ("app/templates/pages/presentation.html", True), ("templates/base.html.j2", True), ("views/index.ejs", True),
    ("static/css/site.css", True), ("static/scss/_theme.scss", True), ("views/show.html.erb", True),
    ("app/templates/Index.HTML", True),
    ("app/views.py", False), ("components/Signup.tsx", False), ("config/app.yaml", False), (".env.example", False),
    ("pages/index.vue", False), ("README.md", False),
])
def test_markup_is_a_page_or_a_stylesheet(source, markup):
    """storage.py reads code and configuration only; consent.py still reads
    markup, because a consent checkbox lives in a template."""
    from scanner.paths import is_markup

    assert is_markup(source) is markup
