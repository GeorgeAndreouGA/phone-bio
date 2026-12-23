"""Biography website: public CV page, private editor, PDF export."""

import logging

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException, SecurityError

from .admin import admin
from .config import Config
from .db import Database
from .public import public
from .security import PrefixMiddleware, apply_security_headers


def create_app(config: Config | None = None) -> Flask:
    config = config or Config.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    app = Flask(__name__)
    app.config.update(
        MAX_CONTENT_LENGTH=256 * 1024,
        SEND_FILE_MAX_AGE_DEFAULT=3600,
        TRUSTED_HOSTS=config.trusted_hosts,
    )
    app.extensions["bio.config"] = config

    database = Database(config.data_dir / "bio.sqlite3")
    database.initialise()
    app.extensions["bio.db"] = database

    app.register_blueprint(public)
    app.register_blueprint(admin, url_prefix="/admin")
    apply_security_headers(app)

    @app.errorhandler(HTTPException)
    def http_error(error):
        if isinstance(error, SecurityError):  # untrusted Host: templates cannot build links
            return "Bad Request", 400, {"Content-Type": "text/plain"}
        if request.path.startswith("/admin/content"):
            return jsonify(error=error.description), error.code
        return render_template("error.html", error=error), error.code

    app.wsgi_app = PrefixMiddleware(app.wsgi_app, config.base_path)
    return app
