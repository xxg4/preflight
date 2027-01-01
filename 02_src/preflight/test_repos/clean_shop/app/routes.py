import json
import os

from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required
from google.cloud import storage

from app import db
from models.user import Consent, User

PRIVACY_POLICY_VERSION = "2026-09-01"

bp = Blueprint("api", __name__)

gcs = storage.Client()


@bp.get("/signup")
def signup_page():
    return render_template("signup.html")


@bp.post("/api/signup")
def signup():
    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    if not email:
        return jsonify(error="email is required"), 400
    if data.get("consent") not in (True, "true", "yes"):
        return jsonify(error="consent to the privacy policy is required"), 400

    user = User(email=email)
    consent = Consent(purpose="account", policy_version=PRIVACY_POLICY_VERSION, granted=True)
    user.consents.append(consent)
    db.session.add(user)
    db.session.commit()

    receipt = {
        "user_id": user.id,
        "purpose": consent.purpose,
        "policy_version": consent.policy_version,
        "recorded_at": consent.recorded_at.isoformat(),
    }
    blob = gcs.bucket(os.environ["GCS_BUCKET"]).blob(f"consent-receipts/{user.id}.json")
    blob.upload_from_string(json.dumps(receipt), content_type="application/json")

    return jsonify(id=user.id), 201


@bp.post("/api/account/email")
@login_required
def change_email():
    data = request.get_json(silent=True) or request.form
    new_email = (data.get("email") or "").strip().lower()
    if not new_email:
        return jsonify(error="email is required"), 400

    current_user.email = new_email
    db.session.commit()
    return jsonify(status="updated")
