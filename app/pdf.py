"""Render the biography to an A4 PDF with WeasyPrint.

WeasyPrint can fetch URLs; here it may only read files from the static folder,
so nothing typed into the biography can reach the network or other files.
"""

import threading
from pathlib import Path
from urllib.parse import unquote, urlsplit

from flask import render_template
from weasyprint import CSS, HTML
from weasyprint.text.fonts import FontConfiguration
from weasyprint.urls import FatalURLFetchingError, URLFetcher

STATIC = (Path(__file__).parent / "static").resolve()
_one_at_a_time = threading.Lock()  # rendering is memory hungry


class StaticFilesOnly(URLFetcher):
    def __init__(self):
        super().__init__(allowed_protocols=("file",), allow_redirects=False)

    def fetch(self, url, headers=None):
        parts = urlsplit(url)
        allowed = (parts.scheme == "file" and not parts.netloc
                   and Path(unquote(parts.path)).resolve().is_relative_to(STATIC))
        if not allowed:
            raise FatalURLFetchingError(f"Refused to fetch {url}")
        return super().fetch(url, headers)


def render_pdf(document: dict, site: str = "") -> bytes:
    html = render_template("pdf.html", doc=document, site=site,
                           contacts=[c for c in document["contacts"] if c["pdf"]])
    with _one_at_a_time:
        fetcher = StaticFilesOnly()
        fonts = FontConfiguration()
        base = STATIC.as_uri() + "/"
        styles = [
            CSS(filename=str(STATIC / "css" / name), font_config=fonts, url_fetcher=fetcher)
            for name in ("fonts.css", "pdf.css")
        ]
        return HTML(string=html, base_url=base, url_fetcher=fetcher).write_pdf(
            stylesheets=styles, font_config=fonts)
