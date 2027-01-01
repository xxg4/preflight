"""Tests for collect.py.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

import logging
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, logged_paths, write_bytes
from scanner import collect
from scanner.collect import collect_files


BROKEN_SHOP_FILES = [
    ".env.example",
    "app/__init__.py",
    "app/routes.py",
    "models/user.py",
    "requirements.txt",
]


def test_broken_shop_yields_exactly_its_source_files():
    assert list(collect_files(BROKEN_SHOP)) == BROKEN_SHOP_FILES


def test_broken_shop_logo_png_is_rejected():
    assert (BROKEN_SHOP / "app" / "static" / "logo.png").is_file(), "fixture lost its binary file"
    files = collect_files(BROKEN_SHOP)
    assert "app/routes.py" in files, "rejecting everything is not rejecting logo.png"
    assert "app/static/logo.png" not in files


def test_clean_shop_yields_exactly_its_source_files():
    assert list(collect_files(CLEAN_SHOP)) == [
        ".env.example",
        "app/__init__.py",
        "app/routes.py",
        "app/templates/signup.html",
        "models/user.py",
        "requirements.txt",
    ]


def test_clean_shop_js_yields_exactly_its_source_files():
    assert list(collect_files(CLEAN_SHOP_JS)) == [
        "app/api/signup/route.ts",
        "components/SignupForm.tsx",
        "db/migrations/001_consents.sql",
        "package.json",
    ]


def test_clean_shop_arabic_consent_text_survives_intact():
    html = collect_files(CLEAN_SHOP)["app/templates/signup.html"]
    assert html.split("\n")[15] == (
        '      <span lang="ar" dir="rtl">'
        "أوافق على سياسة الخصوصية وعلى معالجة بريدي الإلكتروني لإدارة حسابي."
        "</span>"
    )
    assert "\N{REPLACEMENT CHARACTER}" not in html


def test_scanning_the_fixtures_logs_no_warnings(caplog):
    # Warnings mean "evidence may be hidden". Known file types like logo.png must not raise them.
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        collect_files(BROKEN_SHOP)
        collect_files(CLEAN_SHOP)
        collect_files(CLEAN_SHOP_JS)
    assert [record.getMessage() for record in caplog.records] == []


def test_evidence_lines_keep_their_line_numbers():
    files = collect_files(BROKEN_SHOP)
    assert files["models/user.py"].split("\n")[11] == (
        "    national_id = db.Column(db.String(10), unique=True, nullable=False)"
    )
    assert files["app/routes.py"].split("\n")[18] == '@bp.route("/signup", methods=["POST"])'
    assert files[".env.example"].split("\n")[4] == "AWS_REGION=eu-west-1"


NOISE = [
    pytest.param("node_modules/mixpanel-browser/package.json", b'{"name": "mixpanel-browser"}\n', id="node_modules"),
    pytest.param("frontend/node_modules/firebase/package.json", b'{"name": "firebase"}\n', id="nested-node_modules"),
    pytest.param(".git/config", b"[core]\n\tbare = false\n", id=".git"),
    pytest.param("venv/Lib/site-packages/boto3/__init__.py", b"__version__ = '1.34.0'\n", id="venv"),
    pytest.param("models/__pycache__/user.cpython-311.pyc", b"\xa7\r\r\n\x00\x00\x00\x00national_id", id="__pycache__"),
    pytest.param("dist/assets/app.js", b"fetch('/api/signup')\n", id="dist"),
    pytest.param("app/static/icon.SVG", b"<svg><title>Accept terms</title></svg>\n", id="image"),
    pytest.param("tools/migrate.exe", b"MZ\x90\x00\x03\x00\x00\x00", id="binary-by-extension"),
    pytest.param("data/export", b"PK\x03\x04\x14\x00\x00\x00", id="binary-by-content"),
    pytest.param("data/seed_users.json", b'{"national_id": "1000000001"}' + b" " * 205_000, id="over-200kb"),
    pytest.param("package-lock.json", b'{"name": "broken-shop", "lockfileVersion": 3}\n', id="lockfile"),
    pytest.param("app/static/vendor.min.js", b"!function(){var t='terms'}();\n", id="minified"),
]


@pytest.mark.parametrize("rel, data", NOISE)
def test_noise_is_not_collected(tmp_path, rel, data):
    repo = tmp_path / "broken_shop"
    shutil.copytree(BROKEN_SHOP, repo)
    write_bytes(repo, rel, data)
    assert list(collect_files(repo)) == BROKEN_SHOP_FILES


def test_every_file_left_out_is_named_in_a_log_record(tmp_path, caplog):
    repo = tmp_path / "broken_shop"
    shutil.copytree(BROKEN_SHOP, repo)
    for param in NOISE:
        write_bytes(repo, *param.values)
    with caplog.at_level(logging.DEBUG, logger="scanner.collect"):
        files = collect_files(repo)
    logged = logged_paths(caplog, logging.DEBUG)
    for path in repo.rglob("*"):
        rel = path.relative_to(repo).as_posix()
        if not path.is_file() or rel in files:
            continue
        parts = rel.split("/")
        ancestors = {"/".join(parts[:i]) for i in range(1, len(parts))}
        assert logged & ({rel} | ancestors), f"{rel} was left out without a log record"


@pytest.mark.parametrize(
    "rel, data",
    [
        pytest.param("data/seed_users.json", b"x" * 204_801, id="over-200kb"),
        pytest.param("data/export", b"PK\x03\x04\x14\x00\x00\x00", id="binary-by-content"),
    ],
)
def test_skips_that_could_hide_evidence_are_warnings(tmp_path, caplog, rel, data):
    write_bytes(tmp_path, rel, data)
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        collect_files(tmp_path)
    assert rel in logged_paths(caplog, logging.WARNING)


def test_size_limit_is_200kib_inclusive(tmp_path):
    write_bytes(tmp_path, "at_limit.txt", b"a" * 204_800)
    write_bytes(tmp_path, "over_limit.txt", b"a" * 204_801)
    assert list(collect_files(tmp_path)) == ["at_limit.txt"]


def test_invalid_utf8_file_is_kept_and_warned_about(tmp_path, caplog):
    # A cp1252 copyright sign (byte 0xA9) in a header comment must not hide the model below it.
    write_bytes(tmp_path, "models/legacy.py", b"# Copyright \xa9 2024\nnational_id = db.Column(db.String(10))\n")
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        files = collect_files(tmp_path)
    assert files["models/legacy.py"].split("\n") == [
        "# Copyright \N{REPLACEMENT CHARACTER} 2024",
        "national_id = db.Column(db.String(10))",
        "",
    ]
    assert "models/legacy.py" in logged_paths(caplog, logging.WARNING)


def test_utf8_byte_order_mark_is_dropped(tmp_path):
    write_bytes(tmp_path, ".env", b"\xef\xbb\xbfAWS_REGION=eu-west-1\n")
    assert collect_files(tmp_path)[".env"] == "AWS_REGION=eu-west-1\n"


def test_windows_line_endings_become_newlines_without_shifting_lines(tmp_path):
    write_bytes(tmp_path, "app.py", b"import os\r\n\r\nREGION = 'eu-west-1'\r\n")
    assert collect_files(tmp_path)["app.py"] == "import os\n\nREGION = 'eu-west-1'\n"


def test_utf16_file_with_byte_order_mark_is_read_not_treated_as_binary(tmp_path):
    # Windows PowerShell 5.1 writes UTF-16 by default, and UTF-16 text is full of NUL bytes.
    write_bytes(tmp_path, "db/schema.sql", "CREATE TABLE users (national_id CHAR(10));\r\n".encode("utf-16"))
    assert collect_files(tmp_path)["db/schema.sql"] == "CREATE TABLE users (national_id CHAR(10));\n"


def make_directory_link(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            pytest.skip("cannot create directory links here")
        # Symlinks need admin rights on Windows; junctions don't, and os.walk follows them.
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def test_directory_link_leading_outside_the_folder_is_not_followed(tmp_path, caplog):
    write_bytes(tmp_path, "outside/home/.aws/credentials", b"aws_secret_access_key = not-for-the-scanner\n")
    repo = tmp_path / "repo"
    write_bytes(repo, "app.py", b"print('hello')\n")
    make_directory_link(repo / "linked", tmp_path / "outside" / "home")
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        files = collect_files(repo)
    assert list(files) == ["app.py"]
    assert "linked" in logged_paths(caplog, logging.WARNING)


def test_folder_that_cannot_be_listed_is_warned_about(tmp_path, caplog, monkeypatch):
    # os.walk ignores unreadable folders unless told otherwise, which would drop their files silently.
    write_bytes(tmp_path, "app.py", b"x = 1\n")
    write_bytes(tmp_path, "locked/user.py", b"email = db.Column(db.String(255))\n")
    real_scandir = os.scandir

    def scandir(path):
        if Path(path).name == "locked":
            raise PermissionError(13, "Access is denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        files = collect_files(tmp_path)
    assert list(files) == ["app.py"]
    assert "locked" in logged_paths(caplog, logging.WARNING)


def test_parent_folder_named_like_a_skipped_directory_does_not_hide_the_repo(tmp_path):
    repo = tmp_path / "dist" / "build" / "shop"
    write_bytes(repo, "app/routes.py", b"x = 1\n")
    assert list(collect_files(repo)) == ["app/routes.py"]


def test_scanning_a_folder_that_does_not_exist_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        collect_files(tmp_path / "no-such-repo")


def test_scanning_a_file_instead_of_a_folder_raises(tmp_path):
    with pytest.raises(NotADirectoryError):
        collect_files(write_bytes(tmp_path, "requirements.txt", b"flask\n"))


# Storage hints and dependency lists live in these files. None of them may be skipped.
INFRASTRUCTURE_FILES = [
    pytest.param("infra/prod/main.tf", b'provider "aws" {\n  region = "eu-west-1"\n}\n', id="tf"),
    pytest.param("infra/prod/terraform.tfvars", b'region = "eu-west-1"\n', id="tfvars"),
    pytest.param("docker-compose.yml", b"services:\n  db:\n    image: postgres:16\n", id="docker-compose"),
    pytest.param("Dockerfile", b"FROM python:3.11-slim\nENV AWS_REGION=eu-west-1\n", id="Dockerfile"),
    pytest.param("pyproject.toml", b'[project]\ndependencies = ["boto3>=1.34"]\n', id="pyproject"),
    pytest.param("Pipfile", b'[packages]\nmixpanel = "*"\n', id="Pipfile"),
    pytest.param("setup.py", b'setup(install_requires=["boto3"])\n', id="setup.py"),
    pytest.param("config/settings.yaml", b"storage:\n  region: eu-west-1\n", id="app-config-yaml"),
    pytest.param("k8s/deployment.yml", b"env:\n  - name: AWS_REGION\n    value: eu-west-1\n", id="k8s-manifest"),
    pytest.param("app.yaml", b"runtime: python311\n", id="app.yaml"),
    pytest.param("serverless.yml", b"provider:\n  region: eu-west-1\n", id="serverless"),
    pytest.param("vercel.json", b'{"regions": ["fra1"]}\n', id="vercel"),
    pytest.param("netlify.toml", b'[build]\n  command = "npm run build"\n', id="netlify"),
    pytest.param("build/package/Dockerfile", b"FROM python:3.11-slim\n", id="Dockerfile-in-build"),
    pytest.param("build/ci/deploy.yml", b"region: eu-west-1\n", id="ci-config-in-build"),
]


@pytest.mark.parametrize("rel, data", INFRASTRUCTURE_FILES)
def test_infrastructure_and_manifest_files_are_collected(tmp_path, rel, data):
    write_bytes(tmp_path, rel, data)
    assert list(collect_files(tmp_path)) == [rel]


def test_build_folder_yields_only_its_infrastructure_files(tmp_path):
    # A JavaScript build bundles third-party code, whose consent strings would pose as the founder's.
    write_bytes(tmp_path, "build/static/js/main.4f1c2e.chunk.js", b'var t="I agree to the privacy policy";\n')
    write_bytes(tmp_path, "build/index.html", b"<title>Shop</title>\n")
    write_bytes(tmp_path, "build/package/Dockerfile", b"FROM python:3.11-slim\n")
    assert list(collect_files(tmp_path)) == ["build/package/Dockerfile"]


def test_repo_with_region_only_in_terraform_and_packages_only_in_pyproject_is_not_invisible(tmp_path):
    write_bytes(tmp_path, "pyproject.toml", b'[tool.poetry.dependencies]\npython = "^3.11"\nmixpanel = "^4.10"\nboto3 = "^1.34"\n')
    write_bytes(tmp_path, "poetry.lock", b'[[package]]\nname = "boto3"\nversion = "1.34.144"\n')
    write_bytes(tmp_path, "infra/main.tf", b'provider "aws" {\n  region = "eu-west-1"\n}\n\nresource "aws_s3_bucket" "signups" {\n  bucket = "poetry-shop-signups"\n}\n')
    write_bytes(tmp_path, "infra/.terraform.lock.hcl", b'provider "registry.terraform.io/hashicorp/aws" {\n  version = "5.50.0"\n}\n')
    write_bytes(tmp_path, "infra/.terraform/modules/vpc/main.tf", b'variable "region" {\n  default = "us-east-1"\n}\n')
    write_bytes(tmp_path, "infra/.terraform/providers/hashicorp/aws/5.50.0/terraform-provider-aws_v5.50.0_x5.exe", b"MZ\x90\x00")
    write_bytes(tmp_path, "shop/app.py", b"import boto3\n\ns3 = boto3.client('s3')\n")
    files = collect_files(tmp_path)
    assert list(files) == ["infra/main.tf", "pyproject.toml", "shop/app.py"]
    assert files["infra/main.tf"].split("\n")[1] == '  region = "eu-west-1"'
    assert files["pyproject.toml"].split("\n")[3] == 'boto3 = "^1.34"'


# ---------------------------------------------------------------------------
# Bundled copies of published libraries
# ---------------------------------------------------------------------------
#
# A bundled library too big to read would hold a repo back from an all-clear as unread code, and a comment in its own
# source could read as consent evidence. The banners below open the published files, checked against them.

CKEDITOR_BANNER = (b"/*\nCopyright (c) 2003-2015, CKSource - Frederico Knabben. All rights reserved.\n"
                   b"For licensing, see LICENSE.md or http://ckeditor.com/license\n*/\n")
BOOTSTRAP_BANNER = (b"/*!\n * Bootstrap  v5.3.3 (https://getbootstrap.com/)\n * Copyright 2011-2024 The Bootstrap Authors\n"
                    b" * Licensed under MIT (https://github.com/twbs/bootstrap/blob/main/LICENSE)\n */\n")
JQUERY_BANNER = (b"/*!\n * jQuery JavaScript Library v3.7.1\n * https://jquery.com/\n *\n"
                 b" * Copyright OpenJS Foundation and other contributors\n * Released under the MIT license\n"
                 b" * https://jquery.org/license\n */\n")
FONT_AWESOME_BANNER = (b"/*!\n *  Font Awesome 4.7.0 by @davegandy - http://fontawesome.io - @fontawesome\n"
                       b" *  License - http://fontawesome.io/license (Font: SIL OFL 1.1, CSS: MIT License)\n */\n")
TOO_BIG = b"x" * (200 * 1024)


def bundled_skips(caplog) -> dict[str, str]:
    """{file: library} for every bundled-library skip the collector logged."""
    return {record.path: record.bundled_library for record in caplog.records
            if getattr(record, "bundled_library", None)}


@pytest.mark.parametrize("rel, data, library", [
    pytest.param("app/static/ckeditor/ckeditor.js", CKEDITOR_BANNER + TOO_BIG, "CKEditor", id="flask-base-ckeditor"),
    pytest.param("static/css/bootstrap.css", BOOTSTRAP_BANNER + b".btn{}\n", "Bootstrap", id="name-in-file"),
    pytest.param("public/js/jquery-3.7.1.js", JQUERY_BANNER + b"(function(){})();\n", "jQuery", id="jquery"),
    pytest.param("assets/font-awesome-4.7.0/css/all.css", FONT_AWESOME_BANNER + b".fa{}\n", "Font Awesome",
                 id="name-in-a-folder"),
])
def test_a_bundled_library_is_skipped_and_named_whatever_its_size(tmp_path, caplog, rel, data, library):
    write_bytes(tmp_path, rel, data)
    write_bytes(tmp_path, "app/views.py", b"print('mine')\n")
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        files = collect_files(tmp_path)
    assert list(files) == ["app/views.py"]
    assert bundled_skips(caplog) == {rel: library}
    [record] = [record for record in caplog.records if getattr(record, "bundled_library", None)]
    assert collect.bundled_library("unreadable: " + record.getMessage().split(": ", 1)[1]) == library


def test_the_bootstrap_comment_goes_with_the_folder_that_holds_the_banner(tmp_path, caplog):
    """The e-commerce app's case: _images.scss has no banner of its own, bootstrap.scss beside it does, and a partial
    in a subfolder of bootstrap/ counts too. The theme compiled from Bootstrap is not Bootstrap by name."""
    base = "app/static/assets/scss/soft-design-system/bootstrap"
    write_bytes(tmp_path, f"{base}/bootstrap.scss", BOOTSTRAP_BANNER + b'@import "images";\n')
    write_bytes(tmp_path, f"{base}/_images.scss", b"// This is purposefully opt-in via an explicit class\n.img-fluid{}\n")
    write_bytes(tmp_path, f"{base}/mixins/_buttons.scss", b"@mixin button-variant() {}\n")
    write_bytes(tmp_path, "app/static/assets/scss/soft-design-system/_theme.scss", b".theme{}\n")
    write_bytes(tmp_path, "app/static/assets/css/soft-design-system.css", BOOTSTRAP_BANNER + b".theme{}\n")
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        files = collect_files(tmp_path)
    assert set(bundled_skips(caplog)) == {f"{base}/bootstrap.scss", f"{base}/_images.scss",
                                          f"{base}/mixins/_buttons.scss"}
    assert sorted(files) == ["app/static/assets/css/soft-design-system.css",
                             "app/static/assets/scss/soft-design-system/_theme.scss"]


def test_a_file_too_big_to_read_has_to_carry_the_banner_itself(tmp_path, caplog):
    """The amendment is for files under the size limit: a big file inside CKEditor's folder with no banner of its
    own stays unread code, which holds the all-clear back."""
    write_bytes(tmp_path, "static/ckeditor/ckeditor.js", CKEDITOR_BANNER + b"x\n")
    write_bytes(tmp_path, "static/ckeditor/plugins/big.js", TOO_BIG + b"x")
    write_bytes(tmp_path, "static/ckeditor/plugins/small.js", b"var plugin = {};\n")
    # A stylesheet source is a library's only under the size limit, even with the banner: tests 1 to 4 are .js and .css.
    write_bytes(tmp_path, "static/ckeditor/skins/big.scss", CKEDITOR_BANNER + TOO_BIG)
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        files = collect_files(tmp_path)
    assert bundled_skips(caplog) == {"static/ckeditor/ckeditor.js": "CKEditor",
                                     "static/ckeditor/plugins/small.js": "CKEditor"}
    assert files == {}
    size_skips = sorted(record.path for record in caplog.records if "over the" in record.getMessage())
    assert size_skips == ["static/ckeditor/plugins/big.js", "static/ckeditor/skins/big.scss"]


@pytest.mark.parametrize("rel, data", [
    pytest.param("src/bootstrap/bootstrap.css", BOOTSTRAP_BANNER, id="not-under-a-static-folder"),
    pytest.param("static/css/theme.css", BOOTSTRAP_BANNER, id="banner-without-the-name"),
    pytest.param("static/js/jquery.validate.js",
                 b"/*!\n * jQuery Validation Plugin v1.19.5\n * https://jqueryvalidation.org/\n"
                 b" * Released under the MIT license\n */\n", id="a-plugin-with-its-own-banner"),
    pytest.param("static/js/bootstrap-datepicker.js",
                 b"/*!\n * Datepicker for Bootstrap v1.9.0 (https://github.com/uxsolutions/bootstrap-datepicker)\n */\n",
                 id="an-add-on-with-its-own-banner"),
    pytest.param("static/bootstrap/custom.py", BOOTSTRAP_BANNER, id="not-a-front-end-file"),
    pytest.param("static/jquery/app.js", b"// the founder's own code\n$(function(){});\n", id="named-folder-no-banner"),
])
def test_anything_else_stays_the_founders_code(tmp_path, caplog, rel, data):
    write_bytes(tmp_path, rel, data)
    with caplog.at_level(logging.WARNING, logger="scanner.collect"):
        files = collect_files(tmp_path)
    assert list(files) == [rel]
    assert bundled_skips(caplog) == {}


def test_bundled_library_reads_only_the_collectors_own_mark():
    assert collect.bundled_library("unreadable: " + collect.BUNDLED_SKIP.format(library="Font Awesome")) == \
        "Font Awesome"
    assert collect.bundled_library("unreadable: skipped, 511532 bytes is over the 204800-byte limit") is None
    assert collect.bundled_library("unreadable: " + collect.BINARY_SKIP) is None
