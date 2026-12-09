"""Application factory and entry point for ExamPrep Arena."""

import os
from typing import Optional
import click
from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config, ProductionConfig
from database.db import close_db, init_db
from database.seed import seed_database, seed_if_needed
from routes.admin_routes import admin_bp
from routes.main_routes import main_bp
from routes.mock_routes import mock_bp
from routes.practice_routes import practice_bp
from routes.progress_routes import progress_bp
from routes.pyq_routes import pyq_bp
from utils.security import (
    apply_security_headers,
    generate_csrf_token,
    is_admin_authenticated,
    validate_csrf_request,
)


def create_app(config_object=None, database_path: Optional[str] = None, seed: bool = True) -> Flask:
    """Create and configure the ExamPrep Arena Flask application."""
    if config_object is None:
        config_object = ProductionConfig if os.environ.get("EXAMPREP_ENV") == "production" else Config

    if hasattr(config_object, "validate"):
        config_object.validate()

    app = Flask(__name__)
    app.config.from_object(config_object)
    if database_path:
        app.config["DATABASE_PATH"] = database_path

    proxy_count = int(app.config.get("TRUSTED_PROXY_COUNT", 0) or 0)
    if proxy_count > 0:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=proxy_count,
            x_proto=proxy_count,
            x_host=proxy_count,
            x_prefix=proxy_count,
        )

    app.teardown_appcontext(close_db)
    app.before_request(validate_csrf_request)
    app.after_request(apply_security_headers)

    @app.context_processor
    def inject_security_context():
        return {
            "csrf_token": generate_csrf_token,
            "is_admin": is_admin_authenticated(),
        }

    @app.cli.command("reseed")
    def reseed_command():
        """Explicitly re-upsert all default Original, PYQ, and Mock question banks."""
        counts = seed_database(app.config["DATABASE_PATH"])
        click.echo(f"Reseeded database: {counts}")

    app.register_blueprint(main_bp)
    app.register_blueprint(practice_bp)
    app.register_blueprint(pyq_bp)
    app.register_blueprint(mock_bp)
    app.register_blueprint(progress_bp)
    app.register_blueprint(admin_bp)

    with app.app_context():
        init_db(app.config["DATABASE_PATH"])
        if seed:
            seed_if_needed(app.config["DATABASE_PATH"])

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=app.config["DEBUG"], host="127.0.0.1", port=5000)
