"""The shape of the biography, and the only place user input becomes content.

Everything is plain text. Unknown keys are dropped, and links are limited to
schemes that cannot run script.
"""

import json
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

KINDS = ("profile", "timeline", "facts", "text")
LINK_SCHEMES = ("https", "http", "mailto", "tel")
# What an app on the home screen can look like. Each icon has a <symbol> in
# templates/icons.html, each colour a .tile-* class and each wallpaper a .wall-* class.
ICONS = ("folder", "person", "briefcase", "cap", "terminal", "award", "globe", "headphones",
         "code", "network", "star", "book", "music", "gamepad", "camera", "heart", "wrench")
COLORS = ("blue", "brown", "indigo", "black", "amber", "green", "plum", "teal", "red", "slate")
WALLPAPERS = ("network", "graphite", "rings", "dunes")


class ContentError(ValueError):
    pass


def seed_content() -> dict:
    return json.loads(Path(__file__).with_name("seed.json").read_text(encoding="utf-8"))


def _text(source: dict, key: str, where: str, limit: int, required: bool = False, multiline: bool = False) -> str:
    value = source.get(key, "")
    name = f"{where}: {key.replace('_', ' ')}"
    if not isinstance(value, str):
        raise ContentError(f"{name} must be text")
    value = unicodedata.normalize("NFC", value.replace("\r\n", "\n"))
    keep = "\n" if multiline else ""
    value = "".join(c for c in value if c in keep or unicodedata.category(c)[0] != "C").strip()
    if required and not value:
        raise ContentError(f"{name} is required")
    if len(value) > limit:
        raise ContentError(f"{name} is longer than {limit} characters")
    return value


def _link(source: dict, key: str, where: str) -> str:
    value = _text(source, key, where, 300)
    if not value:
        return ""
    try:
        scheme = urlsplit(value).scheme.lower()
    except ValueError:
        scheme = ""
    if scheme not in LINK_SCHEMES or any(c.isspace() for c in value):
        raise ContentError(f"{where}: link must start with https://, http://, mailto: or tel:")
    return value


def _list(source: dict, key: str, where: str, limit: int) -> list:
    value = source.get(key, [])
    if not isinstance(value, list):
        raise ContentError(f"{where}: {key} must be a list")
    if len(value) > limit:
        raise ContentError(f"{where}: at most {limit} {key} are allowed")
    return value


def _object(value, where: str) -> dict:
    if not isinstance(value, dict):
        raise ContentError(f"{where} is not valid")
    return value


def validate(document) -> dict:
    document = _object(document, "Biography")
    profile = _object(document.get("profile"), "Profile")
    wallpaper = _object(document.get("home", {}), "Home screen").get("wallpaper") or "network"
    if wallpaper not in WALLPAPERS:
        raise ContentError("Home screen: unknown wallpaper")

    contacts = []
    for number, item in enumerate(_list(document, "contacts", "Contact details", 12), 1):
        where = f"Contact {number}"
        item = _object(item, where)
        contacts.append({
            "label": _text(item, "label", where, 40, required=True),
            "value": _text(item, "value", where, 160, required=True),
            "url": _link(item, "url", where),
            "web": item.get("web") is True,
            "pdf": item.get("pdf") is True,
        })

    sections = []
    for number, item in enumerate(_list(document, "sections", "Apps", 16), 1):
        where = f"Section {number}"
        item = _object(item, where)
        kind = item.get("kind")
        if kind not in KINDS:
            raise ContentError(f"{where}: unknown layout")
        icon, color = item.get("icon") or "folder", item.get("color") or "slate"
        if icon not in ICONS:
            raise ContentError(f"{where}: unknown icon")
        if color not in COLORS:
            raise ContentError(f"{where}: unknown colour")
        if kind == "profile" and any(s["kind"] == "profile" for s in sections):
            raise ContentError("Only one profile app is allowed")
        section = {
            "title": _text(item, "title", where, 80, required=True),
            "app_name": _text(item, "app_name", where, 18),
            "icon": icon,
            "color": color,
            "kind": kind,
        }
        where = section["title"]

        if kind == "profile":
            pass  # shows the profile and contacts, which are stored once below
        elif kind == "text":
            section["body"] = _text(item, "body", where, 2000, multiline=True)
            section["link_label"] = _text(item, "link_label", where, 80)
            section["link_url"] = _link(item, "link_url", where)
        else:
            section["entries"] = []
            for position, entry in enumerate(_list(item, "entries", where, 30), 1):
                at = f"{where}, entry {position}"
                entry = _object(entry, at)
                if kind == "facts":
                    section["entries"].append({
                        "label": _text(entry, "label", at, 80, required=True),
                        "text": _text(entry, "text", at, 800),
                    })
                else:
                    bullets = [
                        _text({"bullet": b}, "bullet", at, 600) for b in _list(entry, "bullets", at, 12)
                    ]
                    section["entries"].append({
                        "title": _text(entry, "title", at, 160, required=True),
                        "subtitle": _text(entry, "subtitle", at, 160),
                        "period": _text(entry, "period", at, 60),
                        "url": _link(entry, "url", at),
                        "bullets": [b for b in bullets if b],
                    })
        sections.append(section)

    return {
        "profile": {
            "name": _text(profile, "name", "Profile", 80, required=True),
            "headline": _text(profile, "headline", "Profile", 160),
            "summary": _text(profile, "summary", "Profile", 1200, multiline=True),
        },
        "home": {"wallpaper": wallpaper},
        "contacts": contacts,
        "sections": sections,
    }
