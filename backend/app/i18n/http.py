"""HTTP-Seite der Uebersetzung: Middleware, Antwortklasse, Exception-Handler. Anleitung: Docstring von ``app.i18n``."""
from __future__ import annotations

import json
from typing import Any, Mapping, Optional

from fastapi import APIRouter, FastAPI, Request
from fastapi.datastructures import DefaultPlaceholder
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.routing import APIRoute
from fastapi.utils import is_body_allowed_for_status_code
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.i18n.core import (
    CATALOG_DIR, FALLBACK_LANGUAGE, HEADER, PYDANTIC_CATALOG, M, Msg, current_language, localize, parse_language,
    use_language,
)

# Fuer Ueberwachung gedacht, enthaelt keine Meldungen aus dem Katalog.
UNTOUCHED_PATHS = frozenset({"/health"})

INTERNAL_ERROR = M("Internal Server Error")
# Texte, die Starlette/FastAPI selbst als ``detail`` setzen (HTTPException ohne Text, Routing, Body-Parser).
FRAMEWORK_TEXTS: Mapping[str, Msg] = {
    str(m): m for m in (M("Not Found"), M("Method Not Allowed"), M("There was an error parsing the body"))
}


# =====================================================================================================================
# Middleware und Antwortklasse
# =====================================================================================================================
class UILanguageMiddleware:
    """Sprache aus ``X-UI-Language`` fuer die Dauer der Anfrage setzen (reines ASGI, puffert nichts).

    Muss die aeusserste Middleware sein, damit auch Antworten anderer Middlewares (CSRF-403) uebersetzt werden. Ohne
    gueltigen Header wird die Anfrage unveraendert durchgereicht. Mit Header bekommen JSON-Antworten ``Content-Language``
    und ``Vary``; Dateien, Streams, CSV und Metrik-Ausgabe bleiben unberuehrt.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        language = None
        if scope["type"] == "http" and scope["path"] not in UNTOUCHED_PATHS:
            language = parse_language(Headers(scope=scope).get(HEADER))
        if language is None:
            await self.app(scope, receive, send)
            return

        async def send_with_language(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if headers.get("content-type", "").startswith("application/json"):
                    headers["Content-Language"] = language
                    headers.add_vary_header(HEADER)
            await send(message)

        with use_language(language):
            await self.app(scope, receive, send_with_language)


class LocalizedJSONResponse(JSONResponse):
    """``JSONResponse``, die ``Msg``-Werte in der Sprache der Anfrage ausgibt (ohne Sprache: identisch)."""

    def render(self, content: Any) -> bytes:
        return super().render(localize(content))


def localize_router(router: APIRouter) -> None:
    """Dict-Endpunkte eines Routers auf ``LocalizedJSONResponse`` umstellen (vor ``include_router`` aufrufen).

    Endpunkte mit ``response_model`` behalten bewusst die Standardklasse: FastAPI schreibt sie dann direkt mit Pydantic
    (schneller Pfad, gleiche Bytes wie bisher), ``Text``/``Tree``-Felder uebersetzen sich dabei selbst. Eine eigene
    ``default_response_class`` fuer die ganze App wuerde diesen Pfad abschalten.
    """
    for route in router.routes:
        if (
            isinstance(route, APIRoute)
            and route.response_field is None
            and isinstance(route.response_class, DefaultPlaceholder)
            and not getattr(route, "is_json_stream", False)
        ):
            route.response_class = LocalizedJSONResponse


# =====================================================================================================================
# Validierungsfehler
# =====================================================================================================================
PYDANTIC_MESSAGES: Mapping[str, dict[str, str]] = json.loads(
    (CATALOG_DIR / PYDANTIC_CATALOG).read_text(encoding="utf-8"))
# EmailStr meldet als Typ nur "value_error"; der Grund (englisch, von email-validator) bleibt in ``ctx``.
EMAIL_KEY = "value_error.email"
_EMAIL_PREFIX = "value is not a valid email address"


def _validation_key(error: Mapping[str, Any]) -> str:
    if error["type"] == "value_error" and str(error.get("msg", "")).startswith(_EMAIL_PREFIX):
        return EMAIL_KEY
    return error["type"]


def validation_message(error: Mapping[str, Any], language: str) -> str:
    """Text eines Eintrags aus ``exc.errors()``: eigene Meldung des Validators (ohne ``Value error, ``) oder Katalog."""
    context = error.get("ctx") or {}
    cause = context.get("error")
    if error["type"] in ("value_error", "assertion_error") and isinstance(cause, BaseException) and str(cause):
        return localize(str(cause), language)
    entry = PYDANTIC_MESSAGES.get(_validation_key(error), {})
    template = entry.get(language) or entry.get(FALLBACK_LANGUAGE)
    if template is None:
        return error["msg"]
    # Aufzaehlungen baut Pydantic englisch: "'A', 'AAAA' or 'CNAME'"
    params = {k: v.replace(" or ", ", ") if isinstance(v, str) and k.startswith("expected") else v
              for k, v in context.items()}
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return error["msg"]


# =====================================================================================================================
# Exception-Handler
# =====================================================================================================================
async def localized_http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    """Wie FastAPI, aber mit uebersetztem ``detail``."""
    if current_language() is None or not is_body_allowed_for_status_code(exc.status_code):
        return await http_exception_handler(request, exc)
    detail = exc.detail
    if isinstance(detail, str) and not isinstance(detail, Msg):
        detail = FRAMEWORK_TEXTS.get(detail, detail)
    return LocalizedJSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


async def localized_validation_exception_handler(request: Request, exc: RequestValidationError) -> Response:
    """422: nur ``msg`` wird uebersetzt; ``loc``, ``type``, ``input`` und ``ctx`` bleiben."""
    language = current_language()
    if language is None:
        return await request_validation_exception_handler(request, exc)
    errors = [{**e, "msg": validation_message(e, language)} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


async def localized_internal_error_handler(request: Request, exc: Exception) -> Response:
    """Unbehandelter Fehler: ohne Sprache Starlettes ``text/plain``-Antwort, sonst eine lesbare JSON-Meldung.

    Laeuft in Starlettes ``ServerErrorMiddleware``, also ausserhalb der ``UILanguageMiddleware``; die Ausnahme wird
    danach wie bisher weitergereicht und geloggt.
    """
    language: Optional[str] = parse_language(request.headers.get(HEADER))
    if language is None:
        return PlainTextResponse(str(INTERNAL_ERROR), status_code=500)
    return JSONResponse({"detail": INTERNAL_ERROR.render(language)}, status_code=500,
                        headers={"Content-Language": language, "Vary": HEADER})


def install_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, localized_http_exception_handler)
    app.add_exception_handler(RequestValidationError, localized_validation_exception_handler)
    app.add_exception_handler(Exception, localized_internal_error_handler)
