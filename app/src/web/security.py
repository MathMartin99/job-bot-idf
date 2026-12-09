"""Protection des formulaires locaux et rendu des rapports provenant d'annonces."""
import secrets

import nh3
from flask import abort, request, session
from markupsafe import Markup


REPORT_TAGS = {"p", "h1", "h2", "h3", "h4", "strong", "em", "code", "pre", "blockquote",
               "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "hr", "br", "a"}


def clean_report(html):
    return Markup(nh3.clean(html, tags=REPORT_TAGS, attributes={"a": {"href"}},
                            url_schemes={"http", "https"}, url_relative="deny"))


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def protect_forms(app):
    app.secret_key = secrets.token_bytes(32)
    app.config.update(SESSION_COOKIE_SAMESITE="Strict", TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"])
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def verify_token():
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return
        expected = session.get("csrf", "")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(403, "Formulaire expiré ou non reconnu. Rechargez la page puis réessayez.")
