import io
import json
import re
import time

import pytest
from argon2 import PasswordHasher
from pypdf import PdfReader
from weasyprint.urls import FatalURLFetchingError

from app import create_app
from app.config import Config, normalise_base_path
from app.content import ContentError, seed_content, validate
from app.pdf import STATIC, StaticFilesOnly, render_pdf
from app.security import totp_code

PASSWORD = "correct-horse-battery"
HASH = PasswordHasher().hash(PASSWORD)
TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
PRIVATE = {"X-Real-IP": "192.168.1.20"}


def make_app(tmp_path, **overrides):
    settings = dict(data_dir=tmp_path, password_hash=HASH, base_path="/example", cookie_secure=False)
    return create_app(Config(**{**settings, **overrides}))


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    return app.test_client()


def login_token(client):
    page = client.get("/example/admin/login", headers=PRIVATE).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def sign_in(client, password=PASSWORD, username="admin", **fields):
    data = {"csrf": login_token(client), "username": username, "password": password, **fields}
    return client.post("/example/admin/login", data=data, headers=PRIVATE)


def editor(client):
    page = client.get("/example/admin/", headers=PRIVATE).get_data(as_text=True)
    csrf = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    data = json.loads(re.search(r'id="content-data">(.*?)</script>', page, re.S).group(1))
    return csrf, data


def save(client, csrf, data, **headers):
    return client.post("/example/admin/content", json=data,
                       headers={**PRIVATE, "X-CSRF-Token": csrf, **headers})


# -- public site ------------------------------------------------------------

def test_site_lives_under_the_subpath(client):
    page = client.get("/example/")
    assert page.status_code == 200
    assert "/example/static/css/site.css" in page.get_data(as_text=True)
    assert client.get("/example/static/css/site.css").status_code == 200
    assert client.get("/").status_code == 404
    assert client.get("/examples/").status_code == 404


def test_site_also_works_at_the_domain_root(tmp_path):
    client = make_app(tmp_path, base_path="").test_client()
    assert client.get("/").status_code == 200
    assert client.get("/admin/login", headers=PRIVATE).status_code == 200


def test_every_section_is_an_app(client):
    page = client.get("/example/").get_data(as_text=True)
    sections = seed_content()["sections"]
    assert page.count('class="window"') == len(sections)
    for number, section in enumerate(sections, 1):
        assert f'href="#app-{number}"' in page and section["title"] in page


def test_security_headers(client):
    headers = client.get("/example/").headers
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"


def test_unknown_host_is_refused(tmp_path):
    client = make_app(tmp_path, trusted_hosts=["bio.test"]).test_client()
    assert client.get("/example/", headers={"Host": "bio.test"}).status_code == 200
    assert client.get("/example/", headers={"Host": "evil.test"}).status_code == 400


# -- who may reach the admin ---------------------------------------------------

@pytest.mark.parametrize("headers", [
    {},                               # no proxy header: fail closed
    {"X-Real-IP": "203.0.113.5"},     # public address
    {"X-Real-IP": "not-an-address"},
    {"X-Real-IP": "::ffff:203.0.113.5"},
])
def test_admin_is_refused(client, headers):
    for path in ("/example/admin/", "/example/admin/login", "/example/admin/cv.pdf"):
        assert client.get(path, headers=headers).status_code == 403


def test_admin_answers_private_addresses(client):
    assert client.get("/example/admin/login", headers=PRIVATE).status_code == 200
    response = client.get("/example/admin/", headers=PRIVATE)
    assert response.status_code == 302 and response.location == "/example/admin/login"
    assert response.headers["Cache-Control"] == "no-store"


# -- signing in ------------------------------------------------------------------

def test_sign_in_and_out(client):
    response = sign_in(client)
    assert response.status_code == 303
    cookie = next(c for c in response.headers.getlist("Set-Cookie") if "bio_session" in c)
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/example/admin" in cookie

    token = client.get_cookie("bio_session", path="/example/admin").value
    csrf, _ = editor(client)
    client.post("/example/admin/logout", data={"csrf": csrf}, headers=PRIVATE)
    client.set_cookie("bio_session", token, path="/example/admin")  # replay the old cookie
    assert client.get("/example/admin/", headers=PRIVATE).status_code == 302


@pytest.mark.parametrize("username,password", [("admin", "wrong-password!"), ("root", PASSWORD)])
def test_wrong_credentials(client, username, password):
    assert sign_in(client, password=password, username=username).status_code == 401


def test_sign_in_needs_the_csrf_token_and_same_origin(client):
    data = {"csrf": "forged", "username": "admin", "password": PASSWORD}
    assert client.post("/example/admin/login", data=data, headers=PRIVATE).status_code == 400
    data["csrf"] = login_token(client)
    response = client.post("/example/admin/login", data=data,
                           headers={**PRIVATE, "Origin": "https://evil.test"})
    assert response.status_code == 403


def test_guessing_is_throttled(client):
    for _ in range(5):
        assert sign_in(client, password="wrong-password!").status_code == 401
    assert sign_in(client).status_code == 429  # even the right password must wait


def from_env(monkeypatch, tmp_path, **env):
    for name in ("ADMIN_PASSWORD", "TOTP_SECRET", "ADMIN_USERNAME", "ADMIN_ALLOWED_CIDRS",
                 "TRUSTED_HOSTS", "COOKIE_SECURE", "TRUST_PROXY", "BASE_PATH", "SITE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"DATA_DIR": str(tmp_path), **env}.items():
        monkeypatch.setenv(name, value)
    return Config.from_env()


def test_signing_in_with_the_password_from_the_environment(monkeypatch, tmp_path):
    password = "pa$$ word #1 'quoted'"
    config = from_env(monkeypatch, tmp_path, ADMIN_PASSWORD=password, BASE_PATH="/example",
                      COOKIE_SECURE="false")
    assert config.password_hash.startswith("$argon2id$") and password not in config.password_hash
    assert sign_in(create_app(config).test_client(), password=password).status_code == 303


@pytest.mark.parametrize("password", ["", "too-short", "x" * 257])
def test_no_start_without_a_good_password(monkeypatch, tmp_path, password):
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        from_env(monkeypatch, tmp_path, ADMIN_PASSWORD=password)


def test_authenticator_key_is_optional_but_checked(monkeypatch, tmp_path):
    assert from_env(monkeypatch, tmp_path, ADMIN_PASSWORD=PASSWORD).totp_secret == ""
    spaced = from_env(monkeypatch, tmp_path, ADMIN_PASSWORD=PASSWORD, TOTP_SECRET="jbsw y3dp ehpk 3pxp")
    assert spaced.totp_secret == "JBSWY3DPEHPK3PXP"
    for bad in ("short", "not-a-base32-key!", "A" * 17):
        with pytest.raises(RuntimeError, match="TOTP_SECRET"):
            from_env(monkeypatch, tmp_path, ADMIN_PASSWORD=PASSWORD, TOTP_SECRET=bad)


def test_new_password_ends_old_sessions(tmp_path):
    first = make_app(tmp_path).test_client()
    sign_in(first)
    token = first.get_cookie("bio_session", path="/example/admin").value
    second = make_app(tmp_path, password_hash=PasswordHasher().hash("another-password")).test_client()
    second.set_cookie("bio_session", token, path="/example/admin")
    assert second.get("/example/admin/", headers=PRIVATE).status_code == 302


def test_sessions_expire_when_idle(client, monkeypatch):
    sign_in(client)
    later = time.time() + 31 * 60
    monkeypatch.setattr(time, "time", lambda: later)
    assert client.get("/example/admin/", headers=PRIVATE).status_code == 302


def test_authenticator_code(tmp_path):
    client = make_app(tmp_path, totp_secret=TOTP_SECRET).test_client()
    assert sign_in(client, code="000000x").status_code == 401
    code = totp_code(TOTP_SECRET, int(time.time()) // 30)
    assert sign_in(client, code=code).status_code == 303
    other = client.application.test_client()
    assert sign_in(other, code=code).status_code == 401  # a code works once


def test_rfc6238_vector():
    assert totp_code("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59 // 30) == "287082"


# -- editing --------------------------------------------------------------------

def test_saving_updates_the_site(client):
    sign_in(client)
    csrf, data = editor(client)
    data["content"]["profile"]["summary"] = "<script>alert(1)</script>"
    assert save(client, csrf, data).get_json() == {"version": 2}
    page = client.get("/example/").get_data(as_text=True)
    assert "&lt;script&gt;alert(1)" in page and "<script>alert" not in page
    assert save(client, csrf, data).status_code == 409  # stale version


def test_saving_is_protected(client):
    assert save(client, "x", {}).status_code == 401
    sign_in(client)
    csrf, data = editor(client)
    assert save(client, "forged", data).status_code == 403
    assert save(client, csrf, data, Origin="https://evil.test").status_code == 403
    data["content"]["contacts"][0]["url"] = "javascript:alert(1)"
    assert save(client, csrf, data).status_code == 422


def test_hidden_contacts_stay_off_the_site(client):
    sign_in(client)
    csrf, data = editor(client)
    phone = data["content"]["contacts"][1]
    phone["web"] = False
    save(client, csrf, data)
    assert phone["value"] not in client.get("/example/").get_data(as_text=True)


@pytest.mark.parametrize("change", [
    lambda d: d["profile"].update(name=""),
    lambda d: d["profile"].update(name="x" * 81),
    lambda d: d["sections"][0].update(kind="html"),
    lambda d: d["sections"][0].update(icon="../../etc"),
    lambda d: d["sections"][0].update(color='red" onclick="x'),
    lambda d: d["home"].update(wallpaper="url(https://evil.test/x)"),
    lambda d: d["sections"].append(dict(d["sections"][0])),  # a second profile app
    lambda d: d.update(sections=d["sections"] * 3),
    lambda d: d["contacts"][0].update(url="data:text/html,hi"),
    lambda d: d["contacts"][0].update(label=7),
])
def test_invalid_content_is_rejected(change):
    document = seed_content()
    change(document)
    with pytest.raises(ContentError):
        validate(document)


def test_unknown_keys_and_control_characters_are_dropped():
    document = seed_content()
    document["extra"] = "x"
    document["profile"]["name"] = "Name\x00\u202e"
    clean = validate(document)
    assert "extra" not in clean and clean["profile"]["name"] == "Name"


@pytest.mark.parametrize("value", ["/a b", "/a/../b", "/<x>", "/a?b"])
def test_bad_base_path(value):
    with pytest.raises(RuntimeError):
        normalise_base_path(value)


def test_the_editor_can_add_move_and_restyle_apps(client):
    sign_in(client)
    csrf, data = editor(client)
    apps = data["content"]["sections"]
    apps.insert(1, apps.pop())  # move the last app next to the profile
    apps.append({"title": "Projects", "kind": "timeline", "icon": "code", "color": "teal", "entries": []})
    data["content"]["home"]["wallpaper"] = "rings"
    assert save(client, csrf, data).status_code == 200
    page = client.get("/example/").get_data(as_text=True)
    labels = re.findall(r'<span class="label">([^<]+)</span>', page)
    assert labels[:2] == ["Προφίλ", "Ασχολίες"] and "Projects" in labels
    assert "wall-rings" in page and "tile-teal" in page


# -- PDF ---------------------------------------------------------------------------

def test_pdf_download(client):
    sign_in(client)
    response = client.get("/example/admin/cv.pdf", headers=PRIVATE)
    assert response.mimetype == "application/pdf"
    assert response.headers["Content-Disposition"].startswith("attachment")
    reader = PdfReader(io.BytesIO(response.data))
    assert len(reader.pages) == 1
    assert seed_content()["profile"]["name"] in reader.pages[0].extract_text()


def pdf_text(response):
    return PdfReader(io.BytesIO(response.data)).pages[0].extract_text()


def test_pdf_shows_the_domain_the_browser_used(client):
    sign_in(client)
    token = client.get_cookie("bio_session", path="/example/admin").value
    client.set_cookie("bio_session", token, domain="bio.test", path="/example/admin")
    response = client.get("/example/admin/cv.pdf", base_url="https://bio.test", headers=PRIVATE)
    assert "bio.test/example" in pdf_text(response)
    links = [a.get_object()["/A"]["/URI"] for a in PdfReader(io.BytesIO(response.data)).pages[0]["/Annots"]]
    assert "https://bio.test/example/" in links


def test_pdf_falls_back_to_the_configured_domain(tmp_path):
    client = make_app(tmp_path, trusted_hosts=["bio.test", "localhost"]).test_client()
    sign_in(client)
    assert "bio.test/example" in pdf_text(client.get("/example/admin/cv.pdf", headers=PRIVATE))


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1:8080", "192.168.1.5", "raspberrypi.local"])
def test_pdf_never_prints_a_local_address(client, host):
    sign_in(client)
    token = client.get_cookie("bio_session", path="/example/admin").value
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    client.set_cookie("bio_session", token, domain=name, path="/example/admin")
    response = client.get("/example/admin/cv.pdf", base_url=f"http://{host}", headers=PRIVATE)
    assert response.status_code == 200
    assert "Ιστότοπος" not in pdf_text(response)


def test_pdf_prints_site_url_instead_of_the_browser_domain(tmp_path):
    client = make_app(tmp_path, site_url="public.test/cv", trusted_hosts=["admin.corp.test", "localhost"]).test_client()
    sign_in(client)
    token = client.get_cookie("bio_session", path="/example/admin").value
    client.set_cookie("bio_session", token, domain="admin.corp.test", path="/example/admin")
    response = client.get("/example/admin/cv.pdf", base_url="https://admin.corp.test", headers=PRIVATE)
    text = pdf_text(response)
    assert "public.test/cv" in text and "admin.corp.test" not in text
    links = [a.get_object()["/A"]["/URI"] for a in PdfReader(io.BytesIO(response.data)).pages[0]["/Annots"]]
    assert "https://public.test/cv/" in links


@pytest.mark.parametrize("value,address", [
    ("", ""),
    ("example.com", "example.com"),
    (" https://example.com/example/ ", "example.com/example"),
    ("HTTP://www.example.com:8443/a/b", "www.example.com:8443/a/b"),
])
def test_site_url_from_the_environment(monkeypatch, tmp_path, value, address):
    assert from_env(monkeypatch, tmp_path, ADMIN_PASSWORD=PASSWORD, SITE_URL=value).site_url == address


@pytest.mark.parametrize("value", ["example", "exa mple.com", "ftp://example.com", "user@example.com",
                                   "example.com/?q=1", "example.com/<x>"])
def test_bad_site_url(monkeypatch, tmp_path, value):
    with pytest.raises(RuntimeError, match="SITE_URL"):
        from_env(monkeypatch, tmp_path, ADMIN_PASSWORD=PASSWORD, SITE_URL=value)


def test_pdf_needs_a_session(client):
    assert client.get("/example/admin/cv.pdf", headers=PRIVATE).status_code == 302


def test_long_biography_flows_onto_more_pages(app):
    document = validate(seed_content())
    document["sections"] = document["sections"] * 3
    document["contacts"][1]["pdf"] = False
    with app.test_request_context():
        reader = PdfReader(io.BytesIO(render_pdf(document)))
    assert len(reader.pages) >= 2
    assert document["contacts"][1]["value"] not in reader.pages[0].extract_text()


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest/meta-data/",
    "file:///etc/passwd",
    STATIC.as_uri() + "/../config.py",
    STATIC.as_uri() + "/%2e%2e/config.py",
])
def test_pdf_renderer_only_reads_static_files(url):
    with pytest.raises((FatalURLFetchingError, ValueError)):
        StaticFilesOnly().fetch(url)
