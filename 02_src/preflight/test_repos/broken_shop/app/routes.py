import json
import os
from datetime import date

import boto3
from flask import Blueprint, jsonify, request
from mixpanel import Mixpanel

from app import db
from models.user import User

bp = Blueprint("api", __name__)

mp = Mixpanel(os.environ["MIXPANEL_TOKEN"])
s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"), aws_access_key_id="AKIAIOSFODNN7EXAMPLE", aws_secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")


# TODO: add a privacy policy and terms page before launch
@bp.route("/signup", methods=["POST"])
def signup():
    payload = request.get_json()

    user = User(
        email=payload["email"],
        phone=payload["phone"],
        national_id=payload["national_id"],
        date_of_birth=date.fromisoformat(payload["date_of_birth"]),
    )
    db.session.add(user)
    db.session.commit()

    mp.track(str(user.id), "Signed Up", {"email": user.email, "phone": user.phone})
    s3.put_object(
        Bucket=os.environ["S3_BUCKET"],
        Key=f"signups/{user.id}.json",
        Body=json.dumps(user.to_dict()),
    )

    return jsonify(user.to_dict()), 201
