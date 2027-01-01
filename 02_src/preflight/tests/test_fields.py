"""Tests for fields.py.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

import logging

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, write_bytes
from scanner.collect import collect_files
from scanner.fields import find_personal_data_fields


def test_fields_in_broken_shop_match_expected():
    assert find_personal_data_fields(collect_files(BROKEN_SHOP)) == [
        {"field": "email", "source": "models/user.py", "line": 10,
         "snippet": "email = db.Column(db.String(255), unique=True, nullable=False)", "category": "", "confidence": "high"},
        {"field": "phone", "source": "models/user.py", "line": 11,
         "snippet": "phone = db.Column(db.String(20), nullable=False)", "category": "", "confidence": "high"},
        {"field": "national_id", "source": "models/user.py", "line": 12,
         "snippet": "national_id = db.Column(db.String(10), unique=True, nullable=False)", "category": "", "confidence": "high"},
        {"field": "date_of_birth", "source": "models/user.py", "line": 13,
         "snippet": "date_of_birth = db.Column(db.Date, nullable=False)", "category": "", "confidence": "high"},
    ]


def test_fields_in_clean_shop_are_only_its_email_column():
    # id, user_id, created_at, purpose, policy_version, granted, recorded_at: all false alarms if reported.
    assert find_personal_data_fields(collect_files(CLEAN_SHOP)) == [
        {"field": "email", "source": "models/user.py", "line": 12,
         "snippet": "email = db.Column(db.String(255), unique=True, nullable=False)", "category": "", "confidence": "high"},
    ]


def test_fields_in_clean_shop_js_are_none():
    # Its email column is in SQL, which fields.py doesn't read (EXPECTED.md, Known limits): a missed field, never a false alarm.
    assert find_personal_data_fields(collect_files(CLEAN_SHOP_JS)) == []


FIELD_CASES = [
    pytest.param("models/customer.py", '''\
from sqlalchemy.orm import Mapped, mapped_column, relationship


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    nationalId: Mapped[str] = mapped_column(String(10))
    mobile: Mapped[str]
    name: Mapped[str] = mapped_column(String(100))
    orders: Mapped[list["Order"]] = relationship(back_populates="customer")
''', [("nationalId", 7, "high"), ("mobile", 8, "medium"), ("name", 9, "low")], id="typed-model-on-a-person-record"),
    pytest.param("models/order.py", '''\
from app import db


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"))
    id_number = db.Column(db.String(20))
    name = db.Column(db.String(80))
    total_halalas = db.Column(db.Integer)
    created_at = db.Column(db.DateTime)
''', [("id_number", 7, "low")], id="model-that-is-not-a-person-record"),
    pytest.param("models/booking.py", '''\
from app import db


class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    mobile = db.Column(db.String(20))
    email = db.Column(db.String(255))
    city = db.Column(db.String(50))


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
''', [("name", 6, "low"), ("mobile", 7, "medium"), ("email", 8, "high"), ("city", 9, "low")],
        id="high-confidence-column-makes-its-own-record-a-persons"),
    pytest.param("models/subscriber.py", '''\
from app import db


class Subscriber(db.Model):
    email = db.Column(db.String(255), unique=True)
    name = db.Column(db.String(100))
''', [("email", 5, "high"), ("name", 6, "low")], id="subscriber-with-email-and-name"),
    pytest.param("migrations/versions/0001_users.py", '''\
from alembic import op
import sqlalchemy as sa


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("national-id", sa.String(length=10), nullable=True),
        sa.Column("mobile", sa.String(length=20), nullable=True),
        sa.Column("email_verified_at", sa.DateTime(), nullable=True),
    )
    op.add_column("users", sa.Column("natid", sa.String(10)))
''', [("national-id", 9, "high"), ("mobile", 10, "medium"), ("natid", 13, "high")], id="alembic-migration"),
    pytest.param("migrations/versions/0002_customers.py", '''\
from alembic import op
import sqlalchemy as sa


def upgrade():
    op.create_table(
        "customers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("mobile", sa.String(length=20), nullable=True),
    )
''', [("mobile", 9, "medium")], id="plural-table-name-on-the-next-line-without-a-high-column"),
    pytest.param("models/citizen.py", '''\
from app import db


class Citizen(db.Model):
    رقم_الهوية = db.Column(db.String(10), primary_key=True)
    البريد_الالكتروني = db.Column(db.String(255))
    تاريخ_ميلاد = db.Column(db.Date)
    جوال_ولي_الأمر = db.Column(db.String(20))
    الاسم = db.Column(db.String(100))
''', [("رقم_الهوية", 5, "high"), ("البريد_الالكتروني", 6, "high"), ("تاريخ_ميلاد", 7, "high"),
      ("جوال_ولي_الأمر", 8, "high"), ("الاسم", 9, "low")], id="arabic-names"),
    pytest.param("db/tables.py", '''\
import sqlalchemy as sa

metadata = sa.MetaData()
patients = sa.Table("patients", metadata, sa.Column("id", sa.Integer), sa.Column("blood_type", sa.String(3)), sa.Column("mobile", sa.String(20)))
''', [("blood_type", 4, "high"), ("mobile", 4, "medium")], id="core-table-columns-on-one-line"),
    pytest.param("models/profile.py", '''\
from app import db


class Profile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    address_id = db.Column(db.Integer, db.ForeignKey("addresses.id"))
    email_verified = db.Column(db.Boolean, default=False)
    is_mobile = db.Column(db.Boolean)
    has_email = db.Column(db.Boolean)
    phone_confirmed_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime)
''', [], id="keys-flags-and-timestamps"),
    pytest.param("models/subscriber.py", '''\
from app import db


class Subscriber(db.Model):
    email = db.Column(db.String(255), primary_key=True)
    phone_hash = db.Column(db.String(64), index=True)
    has_disability = db.Column(db.Boolean)
    name_hash = db.Column(db.String(64))
''', [("email", 5, "high"), ("phone_hash", 6, "medium"), ("has_disability", 7, "high")], id="natural-key-hash-and-health-flag"),
    pytest.param("models/applicant.py", '''\
from app import db


class Applicant(db.Model):
    nid = db.Column("national_id", db.String(10))
''', [("national_id", 5, "high")], id="explicit-database-column-name"),
    pytest.param("reports/table.py", '''\
from rich.table import Column, Table

table = Table(Column("Email"), Column("Phone"))
''', [], id="column-class-outside-sqlalchemy"),
]


@pytest.mark.parametrize("rel, source, expected", FIELD_CASES)
def test_personal_data_fields_in_models_and_migrations(tmp_path, rel, source, expected):
    write_bytes(tmp_path, rel, source.encode("utf-8"))
    found = find_personal_data_fields(collect_files(tmp_path))
    assert [(finding["field"], finding["line"], finding["confidence"]) for finding in found] == expected


PERSON_RECORD_NAMES = [
    # Every record name raised in review
    *(pytest.param(name, id=name) for name in (
        "Account", "Profile", "Customer", "Member", "Patient", "Subscriber", "Contact", "Client", "Employee", "Applicant",
    )),
    # Arabic: singular and plural, with and without the article and hamza, and two-word names
    pytest.param("مستخدم", id="ar-user"),
    pytest.param("المستخدمين", id="ar-the-users"),
    pytest.param("العملاء", id="ar-the-customers"),
    pytest.param("الأعضاء", id="ar-the-members"),
    pytest.param("المرضى", id="ar-the-patients"),
    pytest.param("حسابات", id="ar-accounts"),
    pytest.param("المشتركين", id="ar-the-subscribers"),
    pytest.param("الموظفين", id="ar-the-employees"),
    pytest.param("المتقدمين", id="ar-the-applicants"),
    pytest.param("الملف_الشخصي", id="ar-the-profile"),
    pytest.param("جهات_الاتصال", id="ar-the-contacts"),
    pytest.param("أولياء_الأمور", id="ar-the-guardians"),
]


@pytest.mark.parametrize("record", PERSON_RECORD_NAMES)
def test_record_named_like_a_person_reports_broad_and_probable_names(tmp_path, record):
    # No high-confidence column here, so the record's name is the only evidence it belongs to a person.
    write_bytes(tmp_path, "models/record.py", (
        f"from app import db\n\n\nclass {record}(db.Model):\n"
        "    name = db.Column(db.String(100))\n    mobile = db.Column(db.String(20))\n"
    ).encode("utf-8"))
    found = find_personal_data_fields(collect_files(tmp_path))
    assert [(finding["field"], finding["line"], finding["confidence"]) for finding in found] == [
        ("name", 5, "low"), ("mobile", 6, "medium"),
    ]


def test_field_snippet_is_redacted_when_captured(tmp_path):
    write_bytes(tmp_path, "models/resident.py", (
        b"from sqlalchemy_utils import EncryptedType\nfrom app import db\n\n\nclass Resident(db.Model):\n"
        b'    national_id = db.Column(EncryptedType(db.String(10), "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"))\n'
    ))
    assert find_personal_data_fields(collect_files(tmp_path)) == [
        {"field": "national_id", "source": "models/resident.py", "line": 6,
         "snippet": 'national_id = db.Column(EncryptedType(db.String(10), "[REDACTED]"))', "category": "", "confidence": "high"},
    ]


def test_line_with_replacement_character_is_warned_about(tmp_path, caplog):
    # A stray byte inside "national_id" breaks the name, so this column can't be matched; say so.
    write_bytes(tmp_path, "models/user.py", (
        b"from app import db\n\n\nclass User(db.Model):\n"
        b"    email = db.Column(db.String(255))\n    nati\xffnal_id = db.Column(db.String(10))\n"
    ))
    with caplog.at_level(logging.WARNING, logger="scanner.fields"):
        found = find_personal_data_fields(collect_files(tmp_path))
    assert [(finding["field"], finding["line"]) for finding in found] == [("email", 5)]
    assert any(
        record.name == "scanner.fields" and record.levelno == logging.WARNING
        and getattr(record, "path", None) == "models/user.py" and getattr(record, "line", None) == 6
        for record in caplog.records
    )


# ---------------------------------------------------------------------------
# Health Data counts only on a person's record (E9)
# ---------------------------------------------------------------------------

HEALTH_CASES = [
    pytest.param("models/patient.py", '''\
from app import db


class Patient(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    disease = db.Column(db.String(50))
    allergies = db.Column(db.Text)
    has_allergy = db.Column(db.Boolean)
    medications = db.Column(db.Text)
    mental_health = db.Column(db.Text)
    disease_encrypted = db.Column(db.LargeBinary)
''', [("disease", 6, "high"), ("allergies", 7, "high"), ("has_allergy", 8, "high"), ("medications", 9, "high"),
      ("mental_health", 10, "high"), ("disease_encrypted", 11, "medium")], id="health-words-on-a-person-record"),
    pytest.param("models/clinic.py", '''\
from app import db


class UserModel(db.Model):
    __tablename__ = "users"
    name = db.Column(db.String(100))
    disease = db.Column(db.String(50))


class BillingModel(db.Model):
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    disease = db.Column(db.String(50))
    amount = db.Column(db.Float)
''', [("name", 6, "low"), ("disease", 7, "high")], id="health-word-counts-on-the-person-table-not-on-billing"),
    pytest.param("models/clinic.py", '''\
from app import db


class Clinic(db.Model):
    name = db.Column(db.String(100))
    vaccination = db.Column(db.String(50))
    treatment = db.Column(db.String(50))
    has_disease = db.Column(db.Boolean)
''', [], id="health-words-never-make-a-record-a-persons"),
    pytest.param("models/patients.py", '''\
from app import db


class المرضى(db.Model):
    المرض = db.Column(db.String(50))
    الأدوية = db.Column(db.Text)
    عدد_المرضى = db.Column(db.Integer)
''', [("المرض", 5, "high"), ("الأدوية", 6, "high")], id="arabic-health-words-whole-words-only"),
]


@pytest.mark.parametrize("rel, source, expected", HEALTH_CASES)
def test_health_data_is_reported_only_on_a_persons_record(tmp_path, rel, source, expected):
    write_bytes(tmp_path, rel, source.encode("utf-8"))
    found = find_personal_data_fields(collect_files(tmp_path))
    assert [(finding["field"], finding["line"], finding["confidence"]) for finding in found] == expected


FARMING_APP = '''\
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Crop(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80))
    disease = db.Column(db.String(80))
    treatment = db.Column(db.String(200))
    symptoms = db.Column(db.Text)


class Farmer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80))
    email = db.Column(db.String(120))
'''


def test_a_farming_apps_crop_disease_is_not_health_data(tmp_path):
    """The case the user named: a crop's disease, treatment and symptoms are about a plant, not a person, so none of them
    is reported, and the farmer's own columns are reported exactly as they were before the health words existed."""
    write_bytes(tmp_path, "models.py", FARMING_APP.encode("utf-8"))

    found = find_personal_data_fields(collect_files(tmp_path))

    assert [(finding["field"], finding["line"], finding["confidence"]) for finding in found] == [
        ("name", 16, "low"), ("email", 17, "high")]


def test_the_health_words_are_the_61_the_user_approved():
    """A change to the list is a change to what counts as Health Data, so it goes back to the user first."""
    from scanner import keywords
    from scanner.fields import _words

    terms = keywords.HEALTH_TERMS
    assert len(terms) == len(set(terms)) == 61
    assert sum(term.isascii() for term in terms) == 43
    other_tiers = keywords.SENSITIVE_TERMS + keywords.DEFINITE_TERMS + keywords.PROBABLE_TERMS + keywords.BROAD_TERMS
    assert not {_words(term) for term in terms} & {_words(term) for term in other_tiers}
    assert not {"result", "systolic", "diastolic", "number", "gmail"} & set(terms)    # tuning, refused by the user
