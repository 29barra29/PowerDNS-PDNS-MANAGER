"""``X-UI-Language`` an der echten App: ohne Header unveraendert, mit Header uebersetzt (3.0.2)."""
from __future__ import annotations

import json
import os
import subprocess
import sys

os.environ.setdefault("JWT_SECRET_KEY", "testsecret")
os.environ.setdefault("DATABASE_URL", "mysql+aiomysql://x:y@127.0.0.1:3306/z")

import pytest  # noqa: E402
from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Query  # noqa: E402
from fastapi.datastructures import DefaultPlaceholder  # noqa: E402
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse  # noqa: E402
from fastapi.routing import APIRoute, iter_route_contexts  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import BaseModel, EmailStr, Field, field_validator  # noqa: E402
from typing import Annotated, Any, Literal, Optional, get_args, get_origin  # noqa: E402

import i18n_baseline  # noqa: E402
import i18n_exceptions  # noqa: E402
from app import main  # noqa: E402
from app.i18n import (  # noqa: E402
    LANGUAGES, LocalizedJSONResponse, M, Text, UILanguageMiddleware, core, current_language, http,
    install_exception_handlers, localize_router,
)

CSRF = "Cross-Site-Anfrage abgelehnt (CSRF-Schutz)"
FOREIGN = [lang for lang in LANGUAGES if lang != "de"]

client = TestClient(main.app, raise_server_exceptions=False)


def _h(language):
    return {"X-UI-Language": language}


def _tr(template, language):
    return core.CATALOG[template][language]


# =====================================================================================================================
# Ohne Header: Byte fuer Byte wie 3.0.1
# =====================================================================================================================
@pytest.mark.parametrize("extra", [None, {"X-UI-Language": "fr"}, {"X-UI-Language": ""}, {"Accept-Language": "hu"}])
def test_responses_without_language_are_identical_to_301(extra):
    expected = json.loads(i18n_baseline.FIXTURE.read_text(encoding="utf-8"))
    assert i18n_baseline.collect(client, extra) == expected


class In(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(min_length=3, max_length=5, pattern="^[a-z]+$")
    kind: Literal["A", "AAAA", "CNAME"] = "A"
    count: int = Field(default=1, ge=1, le=9)
    ratio: float = Field(default=0.5, gt=0, lt=1)
    on: bool = False
    mail: Optional[EmailStr] = None
    tags: list[str] = Field(default=[], min_length=0, max_length=1)
    size: str = "ok"

    @field_validator("size")
    @classmethod
    def _size(cls, v):
        if v == "msg":
            raise ValueError(M("Benutzer nicht gefunden"))
        if v == "plain":
            raise ValueError("Alter Text")
        return v


class Out(BaseModel):
    message: Text
    detail: Optional[Text] = None


CACHED = Out(message=M("Zeitüberschreitung"))
JOBS: list[str] = []


def _mini_router() -> APIRouter:
    router = APIRouter()

    @router.post("/in")
    async def post_in(body: In):
        return {}

    @router.get("/query")
    async def query(limit: Annotated[int, Query(ge=1, le=200)]):
        return {}

    @router.get("/dict")
    async def as_dict(tasks: BackgroundTasks):
        m = M("Benutzer nicht gefunden")
        tasks.add_task(lambda text: JOBS.append(f"{text}"), m)
        return {"message": m, "items": [{"error": M("Zeitüberschreitung")}], "n": 1.0, "s": "ä"}

    @router.get("/sync")
    def sync():
        return {"message": M("Benutzer nicht gefunden"), "language": current_language()}

    @router.get("/model", response_model=Out)
    async def model():
        return {"message": M("Benutzer nicht gefunden"), "detail": None}

    @router.get("/cached")
    async def cached() -> Out:
        return CACHED

    @router.get("/not-found")
    async def not_found():
        raise HTTPException(404, detail=M("Benutzer nicht gefunden"), headers={"X-Extra": "1"})

    @router.get("/structured")
    async def structured():
        raise HTTPException(409, detail={"message": M("Zeitüberschreitung"), "code": "timeout"})

    @router.get("/bare")
    async def bare():
        raise HTTPException(404)

    @router.get("/no-body")
    async def no_body():
        raise HTTPException(304)

    @router.get("/text")
    async def text():
        return PlainTextResponse(M("Benutzer nicht gefunden"))

    @router.get("/stream")
    async def stream():
        async def parts():
            yield b"Benutzer nicht gefunden\n"
            yield b"ende"
        return StreamingResponse(parts(), media_type="text/csv", headers={"Vary": "Cookie"})

    @router.get("/crash")
    async def crash():
        raise RuntimeError("intern")

    return router


def _app(localized: bool) -> FastAPI:
    app = FastAPI()
    router = _mini_router()
    if localized:
        localize_router(router)
        app.add_middleware(UILanguageMiddleware)
        install_exception_handlers(app)
    app.include_router(router)
    return app


mini = TestClient(_app(True), raise_server_exceptions=False)
stock = TestClient(_app(False), raise_server_exceptions=False)

BAD_BODY = {"name": "X", "kind": "MX", "count": 0, "ratio": "x", "on": "vielleicht", "mail": "a", "tags": ["a", "b"],
            "size": "plain", "neu": 1}
MINI_REQUESTS = [("GET", p, None) for p in
                 ("/dict", "/sync", "/model", "/cached", "/not-found", "/structured", "/bare", "/no-body", "/text",
                  "/stream", "/crash", "/query", "/query?limit=999", "/fehlt")] + [
    ("POST", "/in", json.dumps(BAD_BODY)), ("POST", "/in", "{"), ("POST", "/in", "[]"), ("POST", "/in", None),
    ("POST", "/in", json.dumps({"name": "abc", "size": "msg"})), ("POST", "/in", '{"name": "\\ud800"}'),
    ("DELETE", "/dict", None)]


@pytest.mark.parametrize("method, path, body", MINI_REQUESTS)
def test_without_language_same_bytes_as_stock_fastapi(method, path, body):
    """Gegenprobe zu FastAPIs eigenen Handlern und Antwortklassen: Status, Header und Body gleich."""
    kw = {"content": body, "headers": {"Content-Type": "application/json"}}
    ours, theirs = mini.request(method, path, **kw), stock.request(method, path, **kw)
    assert (ours.status_code, sorted(ours.headers.multi_items()), ours.content) == \
        (theirs.status_code, sorted(theirs.headers.multi_items()), theirs.content)


def test_openapi_is_unchanged():
    assert _app(True).openapi() == _app(False).openapi()


# =====================================================================================================================
# Mit Header
# =====================================================================================================================
@pytest.mark.parametrize("language", FOREIGN)
def test_real_app_answers_in_the_requested_language(language):
    """Kleine Auswahl echter Endpunkte je Sprache: nie der deutsche Quelltext."""
    r = client.post("/api/v1/auth/logout", headers={**_h(language), "Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403 and r.json() == {"detail": _tr(CSRF, language)}  # Antwort aus einer Middleware
    assert r.headers["content-language"] == language and r.headers["vary"] == "X-UI-Language"
    assert r.headers["x-frame-options"] == "DENY"

    r = client.get("/api/v1/gibt-es-nicht", headers=_h(language))
    assert r.status_code == 404 and r.json() == {"error": main.NOT_FOUND.render(language)}

    r = client.patch("/api/v1/setup/status", headers=_h(language))
    assert r.status_code == 405 and r.headers["allow"] == "GET"
    assert r.json() == {"detail": http.FRAMEWORK_TEXTS["Method Not Allowed"].render(language)}

    r = client.post("/api/v1/setup/register", headers=_h(language), json={"email": "x", "password": "kurz"})
    assert r.status_code == 422
    texts = {".".join(e["loc"]): e["msg"] for e in r.json()["detail"]}
    pyd = http.PYDANTIC_MESSAGES
    assert texts == {
        "body.username": pyd["missing"][language], "body.email": pyd["value_error.email"][language],
        "body.password": pyd["string_too_short"][language].format(min_length=8),
        "body.display_name": pyd["missing"][language]}


def test_explicit_german():
    r = client.get("/api/v1/gibt-es-nicht", headers=_h("de"))
    assert r.json() == {"error": "Nicht gefunden"} and r.headers["content-language"] == "de"
    r = client.post("/api/v1/auth/logout", headers={**_h("de"), "Sec-Fetch-Site": "cross-site"})
    assert r.json() == {"detail": CSRF}
    r = client.post("/api/v1/auth/login", headers=_h("de"))
    assert {e["msg"] for e in r.json()["detail"]} == {"Pflichtfeld"}


@pytest.mark.parametrize("case", i18n_exceptions.CASES, ids=lambda c: c.name)
def test_main_exception_handlers(case, monkeypatch):
    app = FastAPI()
    app.exception_handlers.update(main.app.exception_handlers)
    app.add_middleware(UILanguageMiddleware)

    @app.get("/boom")
    async def boom():
        raise case.exc

    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/boom")
    assert (r.status_code, r.json()) == (case.status, case.german)
    r = c.get("/boom", headers=_h("en"))
    assert (r.status_code, r.json()) == (case.status, case.english)


def test_mini_app_localized_responses():
    JOBS.clear()
    en = _h("en")
    r = mini.get("/dict", headers=en)
    assert r.json() == {"message": "User not found", "items": [{"error": "Timed out"}], "n": 1.0, "s": "ä"}
    assert JOBS == ["Benutzer nicht gefunden"]  # Hintergrund-Aufgabe (Audit, Mail ...) sieht Deutsch
    assert mini.get("/sync", headers=en).json() == {"message": "User not found", "language": "en"}
    assert mini.get("/model", headers=_h("hu")).json() == {"message": "A felhasználó nem található", "detail": None}
    # dasselbe (gecachte) Objekt in zwei Sprachen und ohne
    assert mini.get("/cached", headers=en).json()["message"] == "Timed out"
    assert mini.get("/cached", headers=_h("sr")).json()["message"] == "Isteklo vreme"
    assert mini.get("/cached").json()["message"] == "Zeitüberschreitung"
    r = mini.get("/not-found", headers=en)
    assert (r.status_code, r.json(), r.headers["x-extra"]) == (404, {"detail": "User not found"}, "1")
    assert mini.get("/structured", headers=en).json() == {"detail": {"message": "Timed out", "code": "timeout"}}
    assert mini.get("/bare", headers=_h("hr")).json() == {"detail": "Nije pronađeno"}
    r = mini.get("/no-body", headers=en)
    assert (r.status_code, r.content) == (304, b"")
    assert current_language() is None


def test_validation_messages():
    r = mini.post("/in", json=BAD_BODY, headers=_h("hr"))
    german = mini.post("/in", json=BAD_BODY).json()["detail"]
    detail = r.json()["detail"]
    assert {e["loc"][-1]: e["msg"] for e in detail} == {
        "name": "Prekratko (najmanja duljina: 3)",
        "kind": "Neispravna vrijednost (dopušteno: 'A', 'AAAA', 'CNAME')",
        "count": "Vrijednost mora biti najmanje 1",
        "ratio": "Ovdje se očekuje broj",
        "on": "Ovdje se očekuje da ili ne (true/false)",
        "mail": "Neispravna adresa e-pošte",
        "tags": "Previše unosa (najviše 1)",
        "size": "Alter Text",  # noch nicht umgestellter Validator: deutscher Text, aber ohne "Value error, "
        "neu": "Nepoznato polje – nije dopušteno",
    }
    # alles ausser msg bleibt wie bisher
    strip = [{k: v for k, v in e.items() if k != "msg"} for e in detail]
    assert strip == [{k: v for k, v in e.items() if k != "msg"} for e in german]
    assert list(detail[0]) == list(german[0])

    def one(body, language="en"):
        headers = {**_h(language), "Content-Type": "application/json"}
        (err,) = mini.post("/in", headers=headers, content=body).json()["detail"]
        return err["msg"]

    assert one(json.dumps({"name": "abc", "size": "msg"})) == "User not found"
    assert one("{") == "Invalid JSON"
    assert one("[]") == "An object is expected here"
    assert one(None) == "This field is required"
    assert one(json.dumps({"name": "ABC"}), "hu") == "Érvénytelen formátum (megengedett minta: ^[a-z]+$)"
    (err,) = mini.get("/query?limit=999", headers=_h("bs")).json()["detail"]
    assert err["msg"] == "Vrijednost može biti najviše 200"


def test_unknown_validation_type_keeps_original_message():
    assert http.validation_message({"type": "uuid_parsing", "msg": "Input should be a valid UUID"}, "hu") == \
        "Input should be a valid UUID"
    # fehlender Kontext darf keine Ausnahme werfen
    assert http.validation_message({"type": "string_too_short", "msg": "original"}, "en") == "original"


def test_unhandled_error_is_readable_and_still_raised():
    r = mini.get("/crash")
    assert (r.status_code, r.headers["content-type"], r.text) == \
        (500, "text/plain; charset=utf-8", "Internal Server Error")
    r = mini.get("/crash", headers=_h("sr"))
    assert r.status_code == 500 and r.json() == {"detail": "Interna greška servera – detalji su u logu servera."}
    assert r.headers["content-language"] == "sr"
    with pytest.raises(RuntimeError, match="intern"):
        TestClient(_app(True)).get("/crash", headers=_h("sr"))


# =====================================================================================================================
# Was unberuehrt bleibt
# =====================================================================================================================
def test_text_stream_and_health_are_untouched(monkeypatch):
    for path in ("/text", "/stream"):
        plain, english = mini.get(path), mini.get(path, headers=_h("en"))
        assert plain.content == english.content
        assert sorted(plain.headers.multi_items()) == sorted(english.headers.multi_items())
    plain, english = client.get("/health"), client.get("/health", headers=_h("en"))
    assert "content-language" not in english.headers and "vary" not in english.headers
    assert set(plain.json()) == set(english.json())


def test_metrics_output_is_untouched_but_errors_are_translated(monkeypatch):
    from types import SimpleNamespace

    async def config():
        return SimpleNamespace(effective_enabled=True)

    async def refresh(cfg):
        return None

    allowed = {"ok": True}
    monkeypatch.setattr(main.metrics_runtime, "get_metrics_config", config)
    monkeypatch.setattr(main.metrics_runtime, "refresh_runtime_gauges", refresh)
    monkeypatch.setattr(main.metrics_runtime, "check_bearer", lambda header, cfg: allowed["ok"])
    r = client.get("/metrics", headers=_h("en"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "content-language" not in r.headers and "vary" not in r.headers
    allowed["ok"] = False
    assert client.get("/metrics").json() == {"detail": "Ungültiger oder fehlender Metrik-Token"}
    assert client.get("/metrics", headers=_h("en")).json() == {"detail": "Invalid or missing metrics token"}


def test_vary_is_merged_not_replaced():
    router = APIRouter()

    @router.get("/x")
    async def x():
        return JSONResponse({}, headers={"Vary": "Origin"})

    app = FastAPI()
    app.include_router(router)
    app.add_middleware(UILanguageMiddleware)
    r = TestClient(app).get("/x", headers=_h("en"))
    assert [v.strip() for v in r.headers["vary"].split(",")] == ["Origin", "X-UI-Language"]


# =====================================================================================================================
# Verdrahtung
# =====================================================================================================================
def _keeps_messages(annotation) -> bool:
    """Modelle (auch in ``list[...]``/``Optional[...]``): ja, dort prueft ``i18n_scan`` die Felder; ``str``/``dict``: nein."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return True
    args = get_args(annotation)
    if get_origin(annotation) is dict:
        args = args[1:]
    return all(map(_keeps_messages, args)) if args else annotation in (int, float, bool, type(None))


@pytest.mark.parametrize("annotation, expected", [
    (Out, True), (list[Out], True), (Optional[Out], True), (dict[str, Out], True), (dict[str, int], True),
    (dict, False), (dict[str, Any], False), (list[str], False), (str, False), (Any, False), (Out | str, False),
])
def test_response_types_that_lose_messages(annotation, expected):
    assert _keeps_messages(annotation) is expected


def test_dict_routes_are_localized_and_models_keep_the_fast_path():
    """``response_model``-Endpunkte muessen bei der Standardklasse bleiben (Default-Platzhalter = direkte
    Serialisierung durch Pydantic); alle anderen API-Endpunkte bekommen ``LocalizedJSONResponse``.

    Ein ``response_model`` muss ein Modell sein: Bei ``-> dict`` oder ``response_model=dict[str, Any]`` wandelt Pydantic
    jede ``Msg`` in einen einfachen ``str`` um, und kein ``Text``/``Tree``-Feld kann die Uebersetzung retten."""
    seen = {"dict": 0, "model": 0}
    for ctx in iter_route_contexts(main.app.routes):
        route = ctx.original_route
        if not isinstance(route, APIRoute) or route.endpoint.__module__ == main.__name__:
            continue
        where = f"{ctx.path} ({route.endpoint.__name__})"
        if ctx.response_field is not None:
            assert isinstance(ctx.response_class, DefaultPlaceholder), where
            returned = ctx.response_field.field_info.annotation
            assert _keeps_messages(returned), \
                f"{where}: Rueckgabetyp {returned} verliert Uebersetzungen – Modell mit Text/Tree oder keinen angeben"
            seen["model"] += 1
        elif isinstance(route.response_class, DefaultPlaceholder):
            pytest.fail(f"nicht uebersetzbar: {where}")
        elif route.response_class is LocalizedJSONResponse:
            seen["dict"] += 1
    assert min(seen.values()) > 20, seen


def test_cors_preflight_allows_the_language_header():
    """CORS wird beim Import aus der Umgebung gebaut -> eigener Prozess."""
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "r = TestClient(app).options('/api/v1/auth/me', headers={'Origin': 'https://panel.example.com',\n"
        "    'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'x-ui-language'})\n"
        "print(r.status_code, r.headers.get('access-control-allow-headers'))\n")
    env = {**os.environ, "ALLOWED_ORIGINS": "https://panel.example.com"}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    line = out.stdout.strip().splitlines()[-1]
    assert line.startswith("200 ") and "X-UI-Language" in line, line
