"""Tests for storage.py.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

import logging

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, logged_paths, write_bytes
from scanner.collect import collect_files
from scanner.storage import find_storage_hints, region_facts, resolve_region


def test_storage_hints_in_broken_shop_match_expected():
    assert find_storage_hints(collect_files(BROKEN_SHOP)) == [
        {"signal": "DATABASE_URL=postgresql://[REDACTED]@broken-shop-db.cx7kq2m9p4ab.eu-west-1.rds.amazonaws.com:5432/shop",
         "source": ".env.example", "line": 4, "implication": ""},
        {"signal": "AWS_REGION=eu-west-1", "source": ".env.example", "line": 5, "implication": ""},
        {"signal": "S3_BUCKET=broken-shop-signups", "source": ".env.example", "line": 6, "implication": ""},
        {"signal": (
            's3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"), '
            'aws_access_key_id="[REDACTED]", aws_secret_access_key="[REDACTED]")'
        ), "source": "app/routes.py", "line": 15, "implication": ""},
    ]


def test_storage_hints_in_clean_shop_are_only_its_three():
    # The DATABASE_URL on 127.0.0.1 (.env.example:5) and os.environ["GCS_BUCKET"] (app/routes.py:44) are false alarms.
    assert find_storage_hints(collect_files(CLEAN_SHOP)) == [
        {"signal": "CLOUD_SQL_INSTANCE=clean-shop-prod:me-central2:clean-shop-db", "source": ".env.example", "line": 6,
         "implication": ""},
        {"signal": "GCP_REGION=me-central2", "source": ".env.example", "line": 7, "implication": ""},
        {"signal": "GCS_BUCKET=clean-shop-consent-receipts", "source": ".env.example", "line": 8, "implication": ""},
    ]


def test_storage_hints_in_clean_shop_js_are_none():
    # pg reads its connection from the environment, so no line names a host, region or bucket.
    assert find_storage_hints(collect_files(CLEAN_SHOP_JS)) == []


@pytest.mark.parametrize("repo, credentials", [
    pytest.param(BROKEN_SHOP, ("shop_admin", "CHANGE_ME", "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"),
                 id="broken_shop"),
    pytest.param(CLEAN_SHOP, ("shop_app", "CHANGE_ME"), id="clean_shop"),
])
def test_storage_hints_never_carry_credentials(repo, credentials):
    hints = repr(find_storage_hints(collect_files(repo)))
    assert [credential for credential in credentials if credential in hints] == []


def test_fixture_regions_resolve_with_their_providers():
    broken, clean = collect_files(BROKEN_SHOP), collect_files(CLEAN_SHOP)
    ireland = [{"region": "eu-west-1", "provider": "aws", "status": "not_in_kingdom", "detail": None}]
    dammam = [{"region": "me-central2", "provider": "gcp", "status": "in_kingdom", "detail": "Dammam"}]
    assert [region_facts(broken, source, line) for source, line in (
        (".env.example", 4), (".env.example", 5), (".env.example", 6), ("app/routes.py", 15),
    )] == [ireland, ireland, [], ireland]
    assert [region_facts(clean, ".env.example", line) for line in (6, 7, 8)] == [dammam, dammam, []]


REGION_RESOLUTIONS = [
    pytest.param("aws", "me-central-1", ("not_in_kingdom", None), id="aws-me-central-1-is-the-uae"),
    pytest.param("alibaba", "me-central-1", ("in_kingdom", "Riyadh"), id="alibaba-me-central-1-is-riyadh"),
    pytest.param("alibaba", "me-east-1", ("not_in_kingdom", None), id="alibaba-me-east-1-is-dubai"),
    pytest.param("gcp", "me-central2", ("in_kingdom", "Dammam"), id="gcp-me-central2-is-dammam"),
    pytest.param("gcp", "me-central1", ("not_in_kingdom", None), id="gcp-me-central1-is-doha"),
    pytest.param("oracle", "me-jeddah-1", ("in_kingdom", "Jeddah"), id="oracle-jeddah"),
    pytest.param("oracle", "me-dubai-1", ("not_in_kingdom", None), id="oracle-dubai"),
    pytest.param("tencent", "me-saudi-arabia", ("in_kingdom", "Riyadh"), id="tencent-saudi-arabia"),
    pytest.param("aws", "eu-west-1", ("not_in_kingdom", None), id="aws-ireland"),
    pytest.param("aws", "me-central-2", ("announced_not_live", "December 2026"), id="aws-announced-region"),
    pytest.param("azure", "saudiarabiaeast", ("announced_not_live", "November 2026"), id="azure-announced-region"),
    pytest.param("azure", "uaenorth", ("not_in_kingdom", None), id="azure-uae-north"),
    pytest.param("huawei", "me-east-1", ("unknown", None), id="huawei-riyadh-id-unconfirmed"),
    pytest.param("vercel", "fra1", ("unknown", None), id="provider-outside-the-tables"),
    pytest.param(None, "me-central-1", ("unknown", None), id="no-provider"),
    pytest.param(None, "me-central2", ("unknown", None), id="no-provider-even-for-a-saudi-code"),
]


@pytest.mark.parametrize("provider, code, expected", REGION_RESOLUTIONS)
def test_region_code_resolves_only_with_its_provider(provider, code, expected):
    assert resolve_region(provider, code) == expected


TWO_PROVIDER_BLOCKS = 'provider "alicloud" {\n  region = "me-central-1"\n}\n\nprovider "aws" {\n  region = "me-central-1"\n}\n'

REGION_PROVIDERS = [
    pytest.param(".env", "ALIBABA_CLOUD_REGION_ID=me-central-1\n", 1,
                 {"region": "me-central-1", "provider": "alibaba", "status": "in_kingdom", "detail": "Riyadh"},
                 id="alibaba-named-on-the-line"),
    pytest.param(".env", "AWS_DEFAULT_REGION=me-central-1\n", 1,
                 {"region": "me-central-1", "provider": "aws", "status": "not_in_kingdom", "detail": None},
                 id="aws-named-on-the-line"),
    pytest.param(".env", "REGION=me-central-1\n", 1,
                 {"region": "me-central-1", "provider": None, "status": "unknown", "detail": None},
                 id="no-provider-named"),
    pytest.param("infra/main.tf", TWO_PROVIDER_BLOCKS, 2,
                 {"region": "me-central-1", "provider": "alibaba", "status": "in_kingdom", "detail": "Riyadh"},
                 id="terraform-provider-block"),
    pytest.param("infra/main.tf", TWO_PROVIDER_BLOCKS, 6,
                 {"region": "me-central-1", "provider": "aws", "status": "not_in_kingdom", "detail": None},
                 id="next-terraform-provider-block"),
    pytest.param("app/storage.py", 'import boto3\n\nREGION = "me-central-1"\ns3 = boto3.client("s3", region_name=REGION)\n', 3,
                 {"region": "me-central-1", "provider": "aws", "status": "not_in_kingdom", "detail": None},
                 id="provider-named-elsewhere-in-the-file"),
    pytest.param("app/storage.py", 'import boto3\nimport oss2\n\nREGION = "me-central-1"\n', 4,
                 {"region": "me-central-1", "provider": None, "status": "unknown", "detail": None},
                 id="two-providers-named-in-the-file"),
    pytest.param("app/uploads.py", 'import boto3\nimport oss2\n\nbucket = oss2.Bucket(auth, "https://oss-me-central-1.aliyuncs.com", "shop-ksa")\n', 4,
                 {"region": "me-central-1", "provider": "alibaba", "status": "in_kingdom", "detail": "Riyadh"},
                 id="line-outranks-a-file-naming-two-providers"),
    pytest.param("k8s/deployment.yaml", "spec:\n  nodeSelector:\n    topology.kubernetes.io/region: ME-CENTRAL2\n", 3,
                 {"region": "me-central2", "provider": "gcp", "status": "in_kingdom", "detail": "Dammam"},
                 id="google-shape-names-its-provider"),
    pytest.param(".env", "OCI_REGION=me-riyadh-1\n", 1,
                 {"region": "me-riyadh-1", "provider": "oracle", "status": "in_kingdom", "detail": "Riyadh"},
                 id="oracle-region-id"),
    pytest.param(".env", "OCI_REGION=ap-singapore-1\n", 1,
                 {"region": "ap-singapore-1", "provider": "oracle", "status": "not_in_kingdom", "detail": None},
                 id="oracle-id-containing-a-tencent-id"),
    pytest.param("infra/azure.tf", 'resource "azurerm_storage_account" "shop" {\n  location = "uaenorth"\n}\n', 2,
                 {"region": "uaenorth", "provider": "azure", "status": "not_in_kingdom", "detail": None},
                 id="azure-region-name"),
    pytest.param(".env", "AWS_REGION=me-central-2\n", 1,
                 {"region": "me-central-2", "provider": "aws", "status": "announced_not_live", "detail": "December 2026"},
                 id="aws-announced-code"),
    pytest.param("infra/api.tf", 'resource "aws_instance" "api" {\n  availability_zone = "me-south-1a"\n}\n', 2,
                 {"region": "me-south-1", "provider": "aws", "status": "not_in_kingdom", "detail": None},
                 id="zone-suffix-dropped"),
    pytest.param("vercel.json", '{\n  "regions": ["fra1"]\n}\n', 2,
                 {"region": "fra1", "provider": "vercel", "status": "unknown", "detail": None},
                 id="vercel-region"),
]


@pytest.mark.parametrize("rel, text, line, expected", REGION_PROVIDERS)
def test_region_provider_comes_from_the_line_its_terraform_block_or_its_file(tmp_path, rel, text, line, expected):
    write_bytes(tmp_path, rel, text.encode("utf-8"))
    assert region_facts(collect_files(tmp_path), rel, line) == [expected]


STORAGE_CASES = [
    pytest.param("infra/main.tf", '''\
provider "aws" {
  region = "eu-west-1"
}

resource "aws_s3_bucket" "signups" {
  bucket = "poetry-shop-signups"
}

resource "aws_s3_bucket_policy" "signups" {
  bucket = aws_s3_bucket.signups.id
}
''', [(2, 'region = "eu-west-1"'), (6, 'bucket = "poetry-shop-signups"')], id="terraform"),
    pytest.param("app/config.py", '''\
import os

REGION = os.getenv("AWS_REGION") or "me-south-1"
BUCKET = os.environ["S3_BUCKET"]
DATABASE_URL = os.environ.get("DATABASE_URL")
''', [(3, 'REGION = os.getenv("AWS_REGION") or "me-south-1"')], id="python-fallback-region"),
    pytest.param("web/storage.js", '''\
const region = process.env.AWS_REGION ?? "eu-central-1";
const bucket = process.env.S3_BUCKET;
''', [(1, 'const region = process.env.AWS_REGION ?? "eu-central-1";')], id="javascript-fallback-region"),
    pytest.param("docker-compose.yml", '''\
services:
  web:
    environment:
      - DATABASE_URL=postgres://app:secret@db:5432/app
      - AWS_REGION=${AWS_REGION:-eu-central-1}
      - S3_BUCKET=${S3_BUCKET}
  db:
    image: postgres:16
''', [(5, "- AWS_REGION=${AWS_REGION:-eu-central-1}")], id="docker-compose"),
    pytest.param("k8s/deployment.yaml", '''\
spec:
  nodeSelector:
    topology.kubernetes.io/region: me-central2
  containers:
    - name: api
      env:
        - name: S3_BUCKET
          value: shop-signups-ksa
        - name: REDIS_URL
          value: redis://redis.default.svc.cluster.local:6379/0
''', [(3, "topology.kubernetes.io/region: me-central2"), (8, "value: shop-signups-ksa")], id="kubernetes-manifest"),
    pytest.param("serverless.yml", '''\
provider:
  name: aws
  region: ${opt:region, 'eu-west-1'}
''', [(3, "region: ${opt:region, 'eu-west-1'}")], id="serverless-default-region"),
    pytest.param("Dockerfile", "FROM python:3.11-slim\nENV S3_BUCKET=shop-signups\n",
                 [(2, "ENV S3_BUCKET=shop-signups")], id="dockerfile"),
    pytest.param(".env", '''\
LOCAL_DB=postgresql://shop:pw@localhost:5432/shop
TEST_DB=mysql://root@127.0.0.1/shop_test
DOCKER_DB=postgres://shop@host.docker.internal/shop
DOCS_DB=postgresql://user:password@db.example.com/app
REPLICA_DB=postgresql://shop:pw@10.0.3.12:5432/shop
MONGO_URL=mongodb+srv://shop:pw@cluster0.ab1cd.mongodb.net/shop
DB_HOST=db1.shop.sa
REDIS_HOST=localhost
AZURE_POSTGRES_HOST=shop-db.postgres.database.azure.com
SMTP_HOST=smtp.shop.sa
ANALYTICS_DB=postgresql+psycopg2://shop:pw@analytics.shop.sa/events
BIND_DB=postgres://shop@0.0.0.0:5432/shop
PGHOST="{{ .Values.postgres.host }}"
''', [(5, "REPLICA_DB=postgresql://[REDACTED]@10.0.3.12:5432/shop"),
      (6, "MONGO_URL=mongodb+srv://[REDACTED]@cluster0.ab1cd.mongodb.net/shop"),
      (7, "DB_HOST=db1.shop.sa"),
      (9, "AZURE_POSTGRES_HOST=shop-db.postgres.database.azure.com"),
      (11, "ANALYTICS_DB=postgresql+psycopg2://[REDACTED]@analytics.shop.sa/events")], id="database-hosts"),
    pytest.param(".env.production", (
        "EXPORTS_URL=https://storage.googleapis.com/shop-exports\n"
        "STRIPE_API=https://api.stripe.com/v1\n"
        "AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https;AccountName=shopdata;"
        "AccountKey=" + "c2hvcGRhdGEta2V5LWV4YW1wbGU=" + ";EndpointSuffix=core.windows.net\n"
    ), [(1, "EXPORTS_URL=https://storage.googleapis.com/shop-exports"),
        (3, "AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https;AccountName=shopdata;"
            "AccountKey=[REDACTED];EndpointSuffix=core.windows.net")], id="storage-services-without-a-region"),
    pytest.param("jobs/export.py", '''\
DAILY_EXPORT = "s3://shop-exports/daily/"
ANALYTICS_INPUT = "gs://clean-shop-analytics/raw"
SCRATCH = f"s3://{bucket}/tmp"
''', [(1, 'DAILY_EXPORT = "s3://shop-exports/daily/"'), (2, 'ANALYTICS_INPUT = "gs://clean-shop-analytics/raw"')],
        id="object-storage-uris"),
    pytest.param("vercel.json", '{\n  "regions": ["fra1"],\n  "functions": {"api/*.py": {"memory": 1024}}\n}\n',
                 [(2, '"regions": ["fra1"],')], id="vercel-regions"),
    pytest.param("config/travel.yaml", "note: Booked the fra1 shuttle for Tuesday\n", [],
                 id="vercel-code-outside-vercel-json"),
    pytest.param(".env", '''\
# AWS_REGION=us-east-1
// region: "eu-west-1"
AWS_REGION=me-central-1  # UAE, until AWS opens in the Kingdom
''', [(3, "AWS_REGION=me-central-1  # UAE, until AWS opens in the Kingdom")], id="commented-out-lines"),
    # Documentation isn't configuration: an example DATABASE_URL in a deployment guide, like flask-base's
    # docs/deploy.md:149, is not where the data lives. Skipped by consent.py's own rule (E5).
    pytest.param("README.md", "# Hosting in me-central2\n\n<!-- was eu-west-1 -->\n", [], id="a-readme-is-not-read"),
    pytest.param("docs/deploy.md", "- Find the `DATABASE_URL` variable, it should look something like "
                 "`postgres://user:secret@ec2-12-345-678-90.compute-1.amazonaws.com:5432/db`\n", [],
                 id="a-deployment-guide-is-not-read"),
    pytest.param("docs/setup.rst", "Set ``AWS_REGION=eu-west-1`` before you deploy.\n", [],
                 id="restructured-text-is-not-read"),
    pytest.param("NOTES.txt", "AWS_REGION=eu-west-1\n", [], id="a-text-file-is-not-read"),
    # Nor is page markup or a stylesheet: a UI kit's page showing pictures from its maker's bucket says nothing about
    # where the app keeps its data.
    pytest.param("app/templates/pages/presentation.html",
                 '<img src="https://s3.amazonaws.com/creativetim_bucket/tim_static_images/vue.jpg" class="img-fluid">\n',
                 [], id="a-template-is-not-read"),
    pytest.param("templates/base.html.j2", "{# AWS_REGION=eu-west-1 #}\n<p>eu-west-1</p>\n", [],
                 id="a-jinja-template-is-not-read"),
    pytest.param("static/css/site.css", ".hero{background:url(https://my-bucket.s3.amazonaws.com/hero.jpg)}\n", [],
                 id="a-stylesheet-is-not-read"),
    pytest.param("app/storage.py", 'BUCKET = "https://my-bucket.s3.eu-west-1.amazonaws.com"\n',
                 [(1, 'BUCKET = "https://my-bucket.s3.eu-west-1.amazonaws.com"')], id="code-still-is"),
    pytest.param("config/app.yaml", '''\
cluster: eu-cluster-1
release: my-app-1
timezone: Asia/Riyadh
token_bucket_size: 100
token_bucket_strategy: sliding-window
rate_limit_bucket: 100
histogram_bucket_count: 12
cache: redis://127.0.0.1:6379/0
''', [], id="lookalikes-that-are-not-storage"),
]


@pytest.mark.parametrize("rel, text, expected", STORAGE_CASES)
def test_storage_hints_from_config_code_and_connection_strings(tmp_path, rel, text, expected):
    write_bytes(tmp_path, rel, text.encode("utf-8"))
    hints = find_storage_hints(collect_files(tmp_path))
    assert [(hint["source"], hint["line"], hint["signal"]) for hint in hints] == [(rel, line, signal) for line, signal in expected]


def test_test_code_is_skipped_for_storage_hints_and_logged(tmp_path, caplog):
    # A region in a moto mock isn't where data lives, any more than a commented-out one (E6).
    write_bytes(tmp_path, "tests/test_upload.py", b'import boto3\n\ns3 = boto3.client("s3", region_name="us-east-1")\n')
    write_bytes(tmp_path, "web/src/upload.spec.ts", b'const bucket = "s3://shop-test-fixtures/uploads";\n')
    write_bytes(tmp_path, "app/upload.py", b'import boto3\n\ns3 = boto3.client("s3", region_name="me-south-1")\n')
    with caplog.at_level(logging.DEBUG, logger="scanner.storage"):
        hints = find_storage_hints(collect_files(tmp_path))
    assert [(hint["source"], hint["line"]) for hint in hints] == [("app/upload.py", 3)]
    assert {"tests/test_upload.py", "web/src/upload.spec.ts"} <= logged_paths(caplog, logging.DEBUG)


def test_storage_line_with_replacement_character_is_warned_about(tmp_path, caplog):
    # A stray byte inside "eu-west-1" hides the region, so this line can't be reported; say so.
    write_bytes(tmp_path, ".env", b"S3_BUCKET=shop-signups\nAWS_REGION=eu-we\xffst-1\n")
    with caplog.at_level(logging.WARNING, logger="scanner.storage"):
        hints = find_storage_hints(collect_files(tmp_path))
    assert [(hint["line"], hint["signal"]) for hint in hints] == [(1, "S3_BUCKET=shop-signups")]
    assert any(
        record.name == "scanner.storage" and record.levelno == logging.WARNING
        and getattr(record, "path", None) == ".env" and getattr(record, "line", None) == 2
        for record in caplog.records
    )


@pytest.mark.parametrize("signal, header", [
    ("'Ocp-Apim-Subscription-Region': 'westus'", True),         # microblog's app/translate.py:12
    ('"ocp-apim-subscription-region": "uaenorth"', True),
    ("AWS_REGION=eu-west-1", False),
    ("DATABASE_URL=postgresql://[REDACTED]@db.eu-west-1.rds.amazonaws.com/shop", False),
])
def test_an_api_region_header_is_where_a_request_is_processed_not_where_data_is_kept(signal, header):
    """Agent 4 says "sent to" for such a line, never "kept at"."""
    from scanner.storage import is_api_region_header

    assert is_api_region_header(signal) is header
