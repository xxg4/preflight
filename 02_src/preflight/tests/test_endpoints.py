"""Tests for endpoints.py.

Expected values are copied by hand from tests/EXPECTED.md, never computed by the scanner.
"""

import logging

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, logged_paths, write_bytes
from scanner.collect import collect_files
from scanner.endpoints import find_collection_endpoints


def test_endpoints_in_broken_shop_match_expected():
    # The decorator on app/routes.py:19 says /signup; app/__init__.py:17 registers its blueprint under /api/v1.
    # S3_BUCKET on app/routes.py:34 is an os.environ read, not a request key (E4).
    assert find_collection_endpoints(collect_files(BROKEN_SHOP)) == [
        {"route": "POST /api/v1/signup", "source": "app/routes.py", "line": 19,
         "fields_accepted": ["email", "phone", "national_id", "date_of_birth"], "auth_required": False},
    ]


def test_endpoints_in_clean_shop_match_expected():
    # Not endpoints: GET /signup on app/routes.py:18 only renders a page (E4), and @login_manager.user_loader on
    # models/user.py:31 isn't a route. Not fields: GCS_BUCKET on line 44 is an os.environ read, and user_id, purpose,
    # policy_version and recorded_at on lines 39-42 are keys of a dict the handler writes.
    assert find_collection_endpoints(collect_files(CLEAN_SHOP)) == [
        {"route": "POST /api/signup", "source": "app/routes.py", "line": 23, "fields_accepted": ["email", "consent"],
         "auth_required": False},
        {"route": "POST /api/account/email", "source": "app/routes.py", "line": 50, "fields_accepted": ["email"],
         "auth_required": True},
    ]


def test_endpoints_in_clean_shop_js_are_none():
    # endpoints.py reads Flask routes only. The Next.js handler on app/api/signup/route.ts:6 is a documented miss, and
    # anything reported here would be a false alarm (C5).
    assert find_collection_endpoints(collect_files(CLEAN_SHOP_JS)) == []


def test_scanning_the_fixtures_logs_no_endpoint_warnings(caplog):
    # A WARNING means a route may be missing or its path incomplete. Every fixture route and prefix can be read.
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        for fixture in (BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS):
            find_collection_endpoints(collect_files(fixture))
    assert [record.getMessage() for record in caplog.records if record.name == "scanner.endpoints"] == []


def endpoints_in(tmp_path, files: dict[str, str]) -> list[tuple[str, str, int, list[str], bool]]:
    for rel, text in files.items():
        write_bytes(tmp_path, rel, text.encode("utf-8"))
    return [
        (endpoint["source"], endpoint["route"], endpoint["line"], endpoint["fields_accepted"], endpoint["auth_required"])
        for endpoint in find_collection_endpoints(collect_files(tmp_path))
    ]


ROUTE_CASES = [
    pytest.param({"app/views.py": '''\
from flask import Blueprint, Flask, request

app = Flask(__name__)
bp = Blueprint("account", __name__)


@app.route("/")
def home():
    return "Shop"


@app.route("/newsletter", methods=["post"])
def newsletter():
    return "subscribed"


@bp.put("/profile")
def replace_profile():
    return "saved"


@bp.patch("/profile")
async def update_profile():
    return "saved"


@bp.delete("/profile")
def delete_profile():
    return "deleted"


@bp.delete("/addresses")
def delete_addresses():
    return request.get_json()["address_ids"]


@bp.get("/search")
def search():
    return request.args.get("q", "")


@bp.get("/me")
def me():
    return request.headers.get("Authorization") or request.cookies.get("session_id")
'''}, [("app/views.py", "POST /newsletter", 12, [], False), ("app/views.py", "PUT /profile", 17, [], False),
       ("app/views.py", "PATCH /profile", 22, [], False), ("app/views.py", "DELETE /addresses", 32, ["address_ids"], False),
       ("app/views.py", "GET /search", 37, ["q"], False)],
        id="decorator-forms-and-gets-that-read-no-input"),
    pytest.param({"app/views.py": '''\
from flask import Flask, render_template, request

app = Flask(__name__)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        return request.form["email"]
    return render_template("signup.html")


@app.get("/contact")
@app.post("/contact")
def contact():
    return request.form.get("message", "")


@app.route("/addresses", methods=("POST", "PUT", "post"))
def save_address():
    return request.get_json()["city"]


def create_app():
    inner = Flask(__name__)

    @inner.route("/feedback", methods=["POST"])
    def feedback():
        return request.values.get("comment")

    return inner
'''}, [("app/views.py", "POST /signup", 6, ["email"], False), ("app/views.py", "POST /contact", 14, ["message"], False),
       ("app/views.py", "POST /addresses", 19, ["city"], False), ("app/views.py", "PUT /addresses", 19, ["city"], False),
       ("app/views.py", "POST /feedback", 27, ["comment"], False)],
        id="only-post-put-and-patch-when-a-handler-accepts-them"),
    pytest.param({
        "api/main.py": '''\
from fastapi import FastAPI, Request

app = FastAPI()


@app.post("/signup")
async def signup(request: Request):
    body = await request.json()
    return body["email"]
''',
        "app/auth.py": '''\
from flask_login import login_required

from app import bp


@bp.post("/logout")
@login_required
def logout():
    return "bye"
''',
        "app/legacy.py": '''\
import flask
from flask import request as req

app = flask.Flask(__name__)


@app.post("/legacy/signup")
def legacy_signup():
    return flask.request.form["email"] + req.args["ref"]
''',
    }, [("app/auth.py", "POST /logout", 6, [], True), ("app/legacy.py", "POST /legacy/signup", 7, ["email", "ref"], False)],
        id="flask-files-only"),
    pytest.param({"app/api.py": '''\
from flask import Blueprint, request

API = "/api/v2"
bp = Blueprint("api", __name__, url_prefix="/shop")


@bp.post(f"{API}/signup")
def signup():
    return request.form["email"]
'''}, [("app/api.py", 'POST f"{API}/signup"', 7, ["email"], False)], id="a-path-that-isnt-a-literal-is-shown-as-code"),
]


@pytest.mark.parametrize("files, expected", ROUTE_CASES)
def test_collection_endpoints_from_each_kind_of_route(tmp_path, files, expected):
    assert endpoints_in(tmp_path, files) == expected


PREFIX_CASES = [
    pytest.param({
        "flaskr/__init__.py": '''\
from flask import Flask


def create_app():
    app = Flask(__name__)

    from . import auth, blog

    app.register_blueprint(auth.bp)
    app.register_blueprint(blog.bp, url_prefix="/blog")
    return app
''',
        "flaskr/auth.py": '''\
from flask import Blueprint, request

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.route("/register", methods=("GET", "POST"))
def register():
    return request.form["username"]
''',
        "flaskr/blog.py": '''\
from flask import Blueprint, request

bp = Blueprint("blog", __name__)


@bp.route("/create", methods=("GET", "POST"))
def create():
    return request.form["title"]
''',
    }, [("flaskr/auth.py", "POST /auth/register", 6, ["username"], False),
        ("flaskr/blog.py", "POST /blog/create", 6, ["title"], False)], id="flask-tutorial-layout-through-relative-imports"),
    pytest.param({
        "src/app/__init__.py": '''\
from flask import Flask


def create_app():
    app = Flask(__name__)
    from app.auth import bp as auth_bp
    app.register_blueprint(auth_bp, url_prefix="/auth/")
    from app.api import bp as api_bp
    app.register_blueprint(api_bp, url_prefix="/api/v2")
    return app
''',
        "src/app/api/__init__.py": '''\
from flask import Blueprint

bp = Blueprint("api", __name__, url_prefix="/api")

from app.api import users
''',
        "src/app/api/users.py": '''\
from flask import request

from app.api import bp


@bp.post("/users")
def create_user():
    return request.get_json()["national_id"]
''',
        "src/app/auth/__init__.py": '''\
from flask import Blueprint

bp = Blueprint("auth", __name__)

from app.auth import routes
''',
        "src/app/auth/routes.py": '''\
from flask import request

from app.auth import bp


@bp.route("/login", methods=["GET", "POST"])
def login():
    return request.form["username"]
''',
    }, [("src/app/api/users.py", "POST /api/v2/users", 6, ["national_id"], False),
        ("src/app/auth/routes.py", "POST /auth/login", 6, ["username"], False)],
        id="flask-mega-tutorial-layout-under-src-where-registration-overrides-the-blueprint"),
    pytest.param({"shop/api.py": '''\
from flask import Blueprint, Flask, request

api = Blueprint("api", __name__, url_prefix="/api")
orders = Blueprint("orders", __name__)
api.register_blueprint(orders, url_prefix="/orders")


@orders.post("")
def create_order():
    return request.form["address"]


def create_app(config):
    app = Flask(__name__)
    if config.get("API_V1"):
        app.register_blueprint(api, url_prefix="/v1")
    app.register_blueprint(api, url_prefix="/v2", name="api_v2")
    return app
'''}, [("shop/api.py", "POST /v1/orders", 8, ["address"], False), ("shop/api.py", "POST /v2/orders", 8, ["address"], False)],
        id="nested-blueprint-registered-twice-in-registration-order"),
]


@pytest.mark.parametrize("files, expected", PREFIX_CASES)
def test_url_prefix_is_added_the_way_flask_registers_blueprints(tmp_path, files, expected):
    assert endpoints_in(tmp_path, files) == expected


def test_url_prefix_that_cant_be_told_is_left_out_and_warned_about(tmp_path, caplog):
    # A prefix that isn't a literal, **options, a loop that passes url_prefix, one name imported twice, and a route on a
    # parameter: guessing any of these could send the founder to a path that doesn't exist, so the path stays as the
    # decorator writes it and a WARNING says so.
    files = {
        "app/__init__.py": '''\
from flask import Flask

from app import admin, billing, public, reports


def create_app(config, options):
    app = Flask(__name__)
    app.register_blueprint(admin.bp, url_prefix=config["ADMIN_PREFIX"])
    app.register_blueprint(billing.bp, **options)
    for blueprint, prefix in ((public.bp, "/public"),):
        app.register_blueprint(blueprint, url_prefix=prefix)
    from app.shop import bp
    app.register_blueprint(bp, url_prefix="/shop")
    from app.blog import bp
    app.register_blueprint(bp, url_prefix="/blog")
    return app
''',
        "app/blog.py": '''\
from flask import Blueprint, request

bp = Blueprint("blog", __name__)


@bp.post("/comments")
def comment():
    return request.form["name"]
''',
        "app/shop.py": '''\
from flask import Blueprint, request

bp = Blueprint("shop", __name__)


@bp.post("/orders")
def order():
    return request.form["address"]
''',
        "app/admin.py": '''\
from flask import Blueprint, request

bp = Blueprint("admin", __name__)


@bp.post("/users")
def create_user():
    return request.form["email"]
''',
        "app/billing.py": '''\
from flask import Blueprint, request

bp = Blueprint("billing", __name__, url_prefix="/billing")


@bp.post("/cards")
def add_card():
    return request.form["card_number"]
''',
        "app/public.py": '''\
from flask import Blueprint, request

bp = Blueprint("public", __name__)


@bp.post("/contact")
def contact():
    return request.form["message"]
''',
        "app/reports.py": '''\
from flask import request


def register(bp):
    @bp.post("/reports")
    def create_report():
        return request.form["title"]
''',
    }
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        assert endpoints_in(tmp_path, files) == [
            ("app/admin.py", "POST /users", 6, ["email"], False), ("app/billing.py", "POST /cards", 6, ["card_number"], False),
            ("app/blog.py", "POST /comments", 6, ["name"], False), ("app/public.py", "POST /contact", 6, ["message"], False),
            ("app/reports.py", "POST /reports", 5, ["title"], False), ("app/shop.py", "POST /orders", 6, ["address"], False),
        ]
    assert [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING] == [
        f"{source}: can't tell whether bp adds a url_prefix, so the path is as the decorator writes it"
        for source in ("app/admin.py:6", "app/billing.py:6", "app/blog.py:6", "app/public.py:6", "app/reports.py:5",
                       "app/shop.py:6")
    ]


def test_blueprints_and_imports_that_loop_dont_hang(tmp_path, caplog):
    files = {
        "app/cycle.py": '''\
from flask import Blueprint, request

from app.names import bp

first = Blueprint("first", __name__)
second = Blueprint("second", __name__)
first.register_blueprint(second, url_prefix="/second")
second.register_blueprint(first, url_prefix="/first")


@first.post("/items")
def add_item():
    return request.form["name"]


@bp.post("/orders")
def add_order():
    return request.form["address"]
''',
        "app/names.py": "from app.cycle import bp\n",
    }
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        assert endpoints_in(tmp_path, files) == [
            ("app/cycle.py", "POST /items", 11, ["name"], False), ("app/cycle.py", "POST /orders", 16, ["address"], False),
        ]
    assert [(record.path, record.line) for record in caplog.records if record.levelno == logging.WARNING] == [
        ("app/cycle.py", 11), ("app/cycle.py", 16),
    ]


FIELD_CASES = [
    pytest.param('''\
from flask import Flask, request

app = Flask(__name__)


@app.post("/kyc")
def kyc():
    national_id = request.form["nationalId"]
    if "consent" not in request.form or request.form.get("nationalId") != national_id:
        return "consent required", 400
    documents = request.files.getlist("documents")
    selfie = request.files["selfie"]
    page = request.args.get("page", 1, type=int)
    tags = request.values.getlist("tags")
    city = request.json.get("city")
    iban = request.get_json()["iban"]
    form = request.form.copy()
    form.pop("csrf_token")
    return iban
''', ["nationalId", "consent", "documents", "selfie", "page", "tags", "city", "iban", "csrf_token"],
        id="every-kind-of-request-input-in-first-read-order"),
    pytest.param('''\
import json

from flask import Flask, request

app = Flask(__name__)


@app.post("/kyc")
def kyc():
    data = request.get_json(silent=True) or {}
    guardian = data["guardian"]
    if data and (child := data.get("child")) and "iqama" in data:
        ids = child["ids"]
        national_id = ids["national_id"]
    members: list = data.get("members", [])
    names = [member["full_name"] for member in members]
    for member in members:
        member.get("date_of_birth")
    extra = json.loads(request.data)
    body = request.json if request.is_json else request.form
    return guardian.get("mobile") or extra["referral_code"] or body["coupon"]
''', ["guardian", "child", "iqama", "ids", "national_id", "members", "full_name", "date_of_birth", "mobile",
      "referral_code", "coupon"], id="through-names-nested-values-loops-and-json-loads"),
    pytest.param('''\
import os

from flask import Flask, jsonify, request, session

app = Flask(__name__)
FIELDS = ("email", "phone")


def referral():
    return request.args["referral"]


@app.post("/kyc")
def kyc():
    email = request.form.get("email", "").strip()
    if "@" not in email or email.split("@")[1] in os.environ["BLOCKED_DOMAINS"]:
        return jsonify(error="invalid email"), 400
    token = request.headers.get("Authorization")
    visitor = request.cookies.get("visitor_id")
    user_id = session["user_id"]
    values = {field: request.form.get(field) for field in FIELDS}
    for field in request.form:
        if "password" in field:
            continue
    payload = request.get_json()
    payload["source"] = "web"
    del payload["csrf_token"]
    receipt = {"user_id": user_id, "email": email}
    return jsonify(receipt=receipt, region=os.environ["AWS_REGION"], referral=referral())
''', ["email"], id="never-environment-headers-cookies-session-written-keys-or-a-values-contents"),
]


@pytest.mark.parametrize("text, expected", FIELD_CASES)
def test_fields_accepted_are_keys_read_from_request_input(tmp_path, text, expected):
    assert [fields for *_, fields, _ in endpoints_in(tmp_path, {"app/kyc.py": text})] == [expected]


def test_auth_required_needs_an_auth_decorator_under_the_route_decorator(tmp_path):
    # A decorator above the route decorator protects nothing: Flask registers the function route() is given.
    # optional=True lets anonymous callers through in Flask-JWT-Extended and Flask-HTTPAuth.
    text = '''\
from flask import Blueprint
from flask_httpauth import HTTPTokenAuth
from flask_jwt_extended import jwt_required
from flask_login import login_required
from flask_security import roles_required

bp = Blueprint("account", __name__)
auth = HTTPTokenAuth()


@bp.post("/account/email")
@login_required
def change_email():
    return "saved"


@login_required
@bp.post("/account/phone")
def change_phone():
    return "saved"


@bp.post("/account/address")
@jwt_required()
def change_address():
    return "saved"


@bp.post("/comments")
@jwt_required(optional=True)
def comment():
    return "saved"


@bp.post("/orders")
@auth.login_required(role="customer")
def order():
    return "saved"


@bp.post("/reviews")
@auth.login_required(optional=True)
def review():
    return "saved"


@bp.put("/admin/users")
@roles_required("admin")
def replace_users():
    return "saved"


@bp.post("/newsletter")
@consent_required
@limiter.limit("5 per minute")
def newsletter():
    return "saved"


@bp.post("/v1/profile")
@login_required
@bp.post("/v2/profile")
def profile():
    return "saved"
'''
    assert [(route, line, auth) for _, route, line, _, auth in endpoints_in(tmp_path, {"app/account.py": text})] == [
        ("POST /account/email", 11, True), ("POST /account/phone", 18, False), ("POST /account/address", 23, True),
        ("POST /comments", 29, False), ("POST /orders", 35, True), ("POST /reviews", 41, False),
        ("PUT /admin/users", 47, True), ("POST /newsletter", 53, False), ("POST /v1/profile", 60, True),
        ("POST /v2/profile", 62, False),
    ]


def test_routes_that_arent_collection_endpoints_are_logged_with_the_reason(tmp_path, caplog):
    write_bytes(tmp_path, "app/views.py", b'''\
from flask import Flask, render_template, request

app = Flask(__name__)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        return request.form["email"]
    return render_template("signup.html")
''')
    with caplog.at_level(logging.DEBUG, logger="scanner.endpoints"):
        find_collection_endpoints(collect_files(CLEAN_SHOP))
        find_collection_endpoints(collect_files(tmp_path))
    assert [record.getMessage() for record in caplog.records if "GET /signup" in record.getMessage()] == [
        "app/routes.py:18: GET /signup isn't a collection endpoint: it accepts none of POST, PUT, PATCH, and its handler "
        "reads no request input",
        "app/views.py:6: GET /signup isn't reported: its handler also accepts POST, which is reported instead",
    ]
    # A route on the Flask app itself has no url_prefix to tell, so nothing is warned about.
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == []


def test_routes_the_scanner_cant_read_are_warned_about(tmp_path, caplog):
    write_bytes(tmp_path, "app/views.py", b'''\
from flask import Flask, request
from flask.views import MethodView
from flask_restful import Api
from flask_restx import Namespace, Resource

app = Flask(__name__)
api = Api(app)
ns = Namespace("users")
METHODS = ["POST"]


class SignupView(MethodView):
    def post(self):
        return request.form["email"]


app.add_url_rule("/signup", view_func=SignupView.as_view("signup"))
api.add_resource(SignupView, "/v1/signup")


@ns.route("/users")
class Users(Resource):
    def post(self):
        return request.get_json()["national_id"]


@app.route("/contact", methods=METHODS)
def contact():
    return request.form["message"]
''')
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        assert find_collection_endpoints(collect_files(tmp_path)) == []
    assert [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING] == [
        "app/views.py:17: add_url_rule() registers routes the scanner doesn't read, so collection endpoints may be missing",
        "app/views.py:18: add_resource() registers routes the scanner doesn't read, so collection endpoints may be missing",
        "app/views.py:21: a route decorator on a class isn't read, so collection endpoints may be missing",
        "app/views.py:27: the route's methods aren't a literal list, so collection endpoints may be missing",
    ]


def test_routes_in_test_code_are_skipped_and_logged(tmp_path, caplog):
    route = b'from flask import Flask, request\n\napp = Flask(__name__)\n\n\n@app.post("/signup")\ndef signup():\n    return request.form["email"]\n'
    for rel in ("tests/test_views.py", "app/views_test.py", "app/views.py"):
        write_bytes(tmp_path, rel, route)
    with caplog.at_level(logging.DEBUG, logger="scanner.endpoints"):
        assert [(source, route) for source, route, *_ in endpoints_in(tmp_path, {})] == [("app/views.py", "POST /signup")]
    assert {"tests/test_views.py", "app/views_test.py"} <= logged_paths(caplog, logging.DEBUG)


def test_route_is_redacted_at_capture(tmp_path):
    # Telegram's documented example token. A bot's webhook path often carries its token so strangers can't call it.
    write_bytes(tmp_path, "app/hooks.py", b'''\
from flask import Flask, request

app = Flask(__name__)


@app.post("/telegram/123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11")
def telegram_webhook():
    return request.get_json()["update_id"]
''')
    assert find_collection_endpoints(collect_files(tmp_path)) == [
        {"route": "POST /telegram/123456:[REDACTED]", "source": "app/hooks.py", "line": 6, "fields_accepted": ["update_id"],
         "auth_required": False},
    ]


def test_python_file_that_cant_be_parsed_is_warned_about(tmp_path, caplog):
    # A Python 2 file can't be parsed, so its routes are unknown; say so instead of reporting nothing silently.
    write_bytes(tmp_path, "legacy/views.py", b'''\
from flask import Flask, request
app = Flask(__name__)
print "signup"


@app.route("/signup", methods=["POST"])
def signup():
    return request.form["email"]
''')
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        assert find_collection_endpoints(collect_files(tmp_path)) == []
    assert "legacy/views.py" in logged_paths(caplog, logging.WARNING)


def test_route_line_with_replacement_character_is_warned_about(tmp_path, caplog):
    # A stray byte inside national_id garbles the key, so Agent 2's national ID question can't match it; say where.
    write_bytes(tmp_path, "app/views.py", (
        b'from flask import Flask, request\n\napp = Flask(__name__)\n\n\n@app.post("/signup")\ndef signup():\n'
        b'    return request.form["nati\xffonal_id"]\n'
    ))
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        assert [(line, fields) for _, _, line, fields, _ in endpoints_in(tmp_path, {})] == [(6, ["nati\N{REPLACEMENT CHARACTER}onal_id"])]
    assert any(
        record.name == "scanner.endpoints" and record.levelno == logging.WARNING
        and getattr(record, "path", None) == "app/views.py" and getattr(record, "line", None) == 8
        for record in caplog.records
    )


# ---------------------------------------------------------------------------
# Files that import nothing from Flask
# ---------------------------------------------------------------------------

def test_a_route_in_a_file_that_imports_nothing_from_flask_is_warned_about(tmp_path, caplog):
    # microblog's app/api/tokens.py: its route sits on a blueprint imported from the package, and the file imports nothing
    # from Flask, so E4 doesn't read it. That stays a miss, but not a silent one. The route in users.py, which
    # does import Flask, is read as before, under the prefix app/__init__.py registers.
    files = {
        "app/__init__.py": '''\
from flask import Flask


def create_app():
    app = Flask(__name__)
    from app.api import bp as api_bp
    app.register_blueprint(api_bp, url_prefix="/api")
    return app
''',
        "app/api/__init__.py": '''\
from flask import Blueprint

bp = Blueprint("api", __name__)

from app.api import tokens, users
''',
        "app/api/tokens.py": '''\
from app import db
from app.api import bp
from app.api.auth import basic_auth


@bp.route("/tokens", methods=["POST"])
@basic_auth.login_required
def get_token():
    token = basic_auth.current_user().get_token()
    db.session.commit()
    return {"token": token}
''',
        "app/api/users.py": '''\
from flask import request

from app.api import bp


@bp.route("/users", methods=["POST"])
def create_user():
    return request.get_json()["email"]
''',
    }
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        assert endpoints_in(tmp_path, files) == [("app/api/users.py", "POST /api/users", 6, ["email"], False)]
    assert [(record.getMessage(), record.path, record.line) for record in caplog.records
            if record.levelno == logging.WARNING] == [
        ("app/api/tokens.py:6: a route decorator in a file that imports nothing from Flask isn't read, so collection "
         "endpoints may be missing", "app/api/tokens.py", 6),
    ]


def test_every_unread_route_shape_in_a_file_without_flask_is_warned_about_and_nothing_else_is(tmp_path, caplog):
    files = {
        # FastAPI shares Flask's shape. Its routes were never read as Flask's (E4); now they aren't passed over silently.
        "api/main.py": '''\
from fastapi import FastAPI

app = FastAPI()


@app.post("/signup")
async def signup(payload: dict):
    return payload["email"]
''',
        # The other unread shapes, in a file whose app and api come from the package rather than from Flask.
        "app/views.py": '''\
from app import api, app
from app.resources import SignupView, Users


app.add_url_rule("/signup", view_func=SignupView.as_view("signup"))
api.add_resource(Users, "/users")


@api.route("/orders")
class Orders:
    def post(self):
        return "created"
''',
        # Decorators that aren't routes stay quiet: a login loader, an error handler, a CLI command, a task and a cache.
        "app/hooks.py": '''\
from app import app, cache, celery, cli, login


@login.user_loader
def load_user(user_id):
    return user_id


@app.errorhandler(404)
def not_found(error):
    return "missing", 404


@cli.command("seed")
def seed():
    return None


@celery.task(bind=True)
def send_email(self, address):
    return address


@cache.cached(timeout=60)
def expensive():
    return 1
''',
        # Test code is skipped before it's read, so its routes aren't warned about either.
        "tests/test_api.py": '''\
from app.api import bp


@bp.route("/fake", methods=["POST"])
def fake():
    return "ok"
''',
    }
    with caplog.at_level(logging.WARNING, logger="scanner.endpoints"):
        assert endpoints_in(tmp_path, files) == []
    assert [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING] == [
        "api/main.py:6: a route decorator in a file that imports nothing from Flask isn't read, so collection endpoints "
        "may be missing",
        "app/views.py:5: add_url_rule() registers routes the scanner doesn't read, so collection endpoints may be missing",
        "app/views.py:6: add_resource() registers routes the scanner doesn't read, so collection endpoints may be missing",
        "app/views.py:9: a route decorator on a class isn't read, so collection endpoints may be missing",
    ]


# ---------------------------------------------------------------------------
# Routes that read nothing but pagination
# ---------------------------------------------------------------------------

def test_a_route_that_only_pages_through_results_isnt_a_collection_endpoint(tmp_path, caplog):
    # Every read is a key from keywords.PAGINATION_KEYS, straight off request input, in each of the three shapes a key is
    # read: .get(), a subscript and "in". A GET /explore?page=2 lists things; it doesn't collect them.
    files = {"app/views.py": '''\
from flask import Flask, request

app = Flask(__name__)


@app.route("/explore")
def explore():
    page = request.args.get("page", 1, type=int)
    return str(page) + request.args.get("sort", "new")


@app.get("/users")
def users():
    return request.args["per_page"] if "cursor" in request.args else request.get_json().get("limit")


@app.delete("/notifications")
def clear_notifications():
    return request.values.get("since")
'''}
    with caplog.at_level(logging.DEBUG, logger="scanner.endpoints"):
        assert endpoints_in(tmp_path, files) == []
    assert [record.getMessage() for record in caplog.records if "isn't a collection endpoint" in record.getMessage()] == [
        "app/views.py:6: GET /explore isn't a collection endpoint: it accepts none of POST, PUT, PATCH, and its handler "
        "reads only pagination keys (page, sort)",
        "app/views.py:12: GET /users isn't a collection endpoint: it accepts none of POST, PUT, PATCH, and its handler "
        "reads only pagination keys (per_page, cursor, limit)",
        "app/views.py:17: DELETE /notifications isn't a collection endpoint: it accepts none of POST, PUT, PATCH, and its "
        "handler reads only pagination keys (since)",
    ]


def test_a_route_mixing_a_pagination_key_with_another_key_is_still_reported(tmp_path):
    # The case the pagination rule must never lose: a page number beside a real field. Both keys are kept.
    files = {"app/views.py": '''\
from flask import Flask, request

app = Flask(__name__)


@app.get("/users")
def search_users():
    return request.args.get("page") + request.args.get("email")
'''}
    assert endpoints_in(tmp_path, files) == [("app/views.py", "GET /users", 6, ["page", "email"], False)]


def test_a_route_that_accepts_post_is_reported_whatever_keys_it_reads(tmp_path):
    # microblog's POST /auth/login reads only next, and POST /auth/register reads nothing the scanner can see: both take
    # credentials through a Flask-WTF form. A POST, PUT or PATCH collects by its method (E4), so the pagination rule never
    # applies to one. Applied to them, it would drop the two routes that matter most.
    files = {"app/auth.py": '''\
from flask import Flask, redirect, render_template, request

app = Flask(__name__)


@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        return redirect(request.args.get("next"))
    return render_template("login.html", form=form)


@app.route("/register", methods=["GET", "POST"])
def register():
    form = RegistrationForm()
    return render_template("register.html", form=form)


@app.patch("/posts")
def update_posts():
    return request.args.get("page")
'''}
    assert endpoints_in(tmp_path, files) == [
        ("app/auth.py", "POST /login", 6, ["next"], False), ("app/auth.py", "POST /register", 14, [], False),
        ("app/auth.py", "PATCH /posts", 20, ["page"], False),
    ]


def test_a_route_that_reads_request_input_any_other_way_is_still_reported(tmp_path):
    # The rule drops a route only when every read of request input is a pagination key read straight off it. Input taken
    # whole, held in a name, read with a computed key or under another spelling could hold anything, so each stays.
    files = {"app/views.py": '''\
from flask import Flask, request

app = Flask(__name__)


@app.get("/export")
def export():
    return request.args.get("page") + str(request.args.to_dict())


@app.get("/feed")
def feed():
    args = request.args
    return args.get("page")


@app.get("/filter")
def filter_items():
    return request.args.get("page") + request.args.get(FIELD)


@app.get("/search")
def search():
    return request.args


@app.get("/posts")
def posts():
    return request.args.get("perPage")
'''}
    assert [(route, fields) for _, route, _, fields, _ in endpoints_in(tmp_path, files)] == [
        ("GET /export", ["page"]), ("GET /feed", ["page"]), ("GET /filter", ["page"]), ("GET /search", []),
        ("GET /posts", ["perPage"]),
    ]
