from datetime import datetime, timezone
from urllib.parse import urlsplit

from flask import Blueprint, current_app, render_template

public = Blueprint("public", __name__)


def dock_icon(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme in ("mailto", "tel"):
        return "mail" if parts.scheme == "mailto" else "handset"
    host = (parts.hostname or "").removeprefix("www.")
    return {"linkedin.com": "badge", "github.com": "code", "youtube.com": "play"}.get(host, "link")


@public.get("/")
def index():
    document, _, updated_at = current_app.extensions["bio.db"].load_content()
    contacts = [c for c in document["contacts"] if c["web"]]
    return render_template(
        "site.html",
        doc=document,
        contacts=contacts,
        dock=[dict(c, icon=dock_icon(c["url"])) for c in contacts if c["url"]][:4],
        updated=datetime.fromtimestamp(updated_at, timezone.utc).strftime("%d/%m/%Y"),
    )


@public.get("/healthz")
def healthz():
    current_app.extensions["bio.db"].load_content()
    return "ok", 200, {"Content-Type": "text/plain"}
