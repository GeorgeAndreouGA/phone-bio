"""The private editor. Every route here is limited to the allowed networks."""

import io
import ipaddress
import logging
import secrets
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from flask import (Blueprint, abort, current_app, g, jsonify, redirect, render_template,
                   request, send_file, url_for)

from . import security
from .content import ContentError, validate
from .db import VersionConflict
from .pdf import render_pdf

admin = Blueprint("admin", __name__)
log = logging.getLogger("bio.admin")
hasher = PasswordHasher()


def config():
    return current_app.extensions["bio.config"]


def database():
    return current_app.extensions["bio.db"]


def sessions() -> security.Sessions:
    cfg = config()
    return security.Sessions(database(), cfg.password_hash, cfg.session_idle_seconds, cfg.session_max_seconds)


def cookie_name(name: str) -> str:
    return f"__Secure-bio_{name}" if config().cookie_secure else f"bio_{name}"


def cookie_options() -> dict:
    return {"path": config().base_path + "/admin", "secure": config().cookie_secure,
            "httponly": True, "samesite": "Strict"}


def current_session():
    return sessions().load(request.cookies.get(cookie_name("session")))


@admin.before_request
def restrict_network():
    address = security.client_ip(config().trust_proxy)
    if address is None or not any(address in network for network in config().admin_networks):
        log.warning("refused admin request ip=%s path=%s", address, request.path)
        abort(403, "This page is only available from the private network.")
    g.client_ip = str(address)


@admin.get("/", strict_slashes=False)
def editor():
    session = current_session()
    if not session:
        return redirect(url_for("admin.login"))
    document, version, _ = database().load_content()
    return render_template("admin/editor.html", csrf=session.csrf,
                           data={"content": document, "version": version})


def login_page(error: str = "", status: int = 200):
    token = request.cookies.get(cookie_name("login")) or secrets.token_urlsafe(32)
    document, _, _ = database().load_content()
    response = current_app.make_response(
        (render_template("admin/login.html", csrf=token, error=error, doc=document,
                         totp=bool(config().totp_secret)), status))
    response.set_cookie(cookie_name("login"), token, max_age=3600, **cookie_options())
    return response


@admin.get("/login")
def login():
    if current_session():
        return redirect(url_for("admin.editor"))
    return login_page()


@admin.post("/login")
def login_submit():
    security.require_same_origin()
    if not security.tokens_match(request.form.get("csrf", ""), request.cookies.get(cookie_name("login"), "")):
        return login_page("The page expired. Try signing in again.", 400)
    if not security.reserve_login_attempt(database(), g.client_ip):
        log.warning("login throttled ip=%s", g.client_ip)
        return login_page("Too many attempts. Wait 15 minutes, then try again.", 429)

    username = request.form.get("username", "")[:80]
    password = request.form.get("password", "")[:256]
    try:
        # Verify even when the username is wrong, so timing reveals nothing.
        password_ok = hasher.verify(config().password_hash, password)
    except Argon2Error:
        password_ok = False
    ok = password_ok and security.tokens_match(username, config().admin_username)
    if ok and config().totp_secret:
        code = request.form.get("code", "").replace(" ", "")
        ok = security.use_totp_code(database(), config().totp_secret, code)
    if not ok:
        log.warning("failed login ip=%s", g.client_ip)
        wrong = "username, password or code" if config().totp_secret else "username or password"
        return login_page(f"That {wrong} is not right.", 401)

    security.clear_login_attempts(database(), g.client_ip)
    log.info("signed in ip=%s", g.client_ip)
    response = redirect(url_for("admin.editor"), code=303)
    response.set_cookie(cookie_name("session"), sessions().create(), **cookie_options())
    response.delete_cookie(cookie_name("login"), **cookie_options())
    return response


@admin.post("/logout")
def logout():
    security.require_same_origin()
    session = current_session()
    if session and not security.tokens_match(request.form.get("csrf", ""), session.csrf):
        abort(403, "The page expired. Reload and try again.")
    sessions().delete(request.cookies.get(cookie_name("session")))
    response = redirect(url_for("admin.login"), code=303)
    response.delete_cookie(cookie_name("session"), **cookie_options())
    return response


@admin.post("/content")
def save():
    security.require_same_origin()
    session = current_session()
    if not session:
        return jsonify(error="Your session ended."), 401
    if not security.tokens_match(request.headers.get("X-CSRF-Token", ""), session.csrf):
        return jsonify(error="The page expired. Reload and try again."), 403

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or type(payload.get("version")) is not int:
        return jsonify(error="The request was not understood."), 400
    try:
        document = validate(payload.get("content"))
        version = database().save_content(document, payload["version"])
    except ContentError as error:
        return jsonify(error=str(error)), 422
    except VersionConflict:
        return jsonify(error="The biography was changed somewhere else. Reload to get the latest version."), 409
    log.info("biography saved version=%s ip=%s", version, g.client_ip)
    return jsonify(version=version)


def is_domain_name(host: str) -> bool:
    """True for a name like example.com, false for localhost, IP addresses and home network names."""
    name = urlsplit("//" + host).hostname or ""
    if "." not in name or name.endswith((".local", ".lan", ".internal", ".home.arpa")):
        return False
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return True
    return False


def site_address() -> str:
    """The public site as "domain/path", to print on the PDF, or "" if no domain is known.

    SITE_URL wins. Without it the domain is the one in the browser's address bar (Flask has
    already checked it against TRUSTED_HOSTS), and someone editing through a local address
    gets the first configured domain.
    """
    if config().site_url:
        return config().site_url
    for host in (request.host, *(config().trusted_hosts or ())):
        host = host.lstrip(".")
        if is_domain_name(host):
            return host + config().base_path
    return ""


@admin.get("/cv.pdf")
def cv_pdf():
    if not current_session():
        return redirect(url_for("admin.login"))
    document, _, _ = database().load_content()
    return send_file(
        io.BytesIO(render_pdf(document, site_address())),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"Βιογραφικό - {document['profile']['name']}.pdf",
    )
