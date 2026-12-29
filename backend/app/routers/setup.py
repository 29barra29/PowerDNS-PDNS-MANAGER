"""First-run setup endpoints (bewusst klein gehalten).

Der Abschluss von ``POST /setup/register`` laeuft ueber ``services.login_session.complete_login`` (F10 3.4):
gleiches Cookie, gleiches User-Objekt und Audit ``LOGIN`` (``method: "setup"``) wie bei jeder Anmeldung.
"""
import logging
from fastapi import APIRouter, HTTPException, status, Request
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, EmailStr, Field

from app.core.database import DbRead, DbWrite
from app.core.auth import hash_password, MIN_PASSWORD_LENGTH
from app.i18n import M
from app.models.models import User, SystemSetting
from app.core.config import settings
from app.services.login_session import complete_login
from app.services.password_reset_mail import is_loopback_url

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/setup", tags=["Setup"])


class SetupStatus(BaseModel):
    is_setup_complete: bool
    has_users: bool
    registration_enabled: bool
    app_name: str
    app_version: str


class RegisterFirstUser(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
    email: EmailStr
    password: str = Field(..., min_length=MIN_PASSWORD_LENGTH, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=100)


@router.get("/status", response_model=SetupStatus)
async def get_setup_status(db: DbRead):
    """Check if initial setup is complete."""
    user_count = await db.scalar(select(func.count(User.id)))
    has_users = user_count > 0
    registration_enabled = settings.ENABLE_REGISTRATION
    is_setup_complete = has_users or not registration_enabled
    return SetupStatus(
        is_setup_complete=is_setup_complete,
        has_users=has_users,
        registration_enabled=registration_enabled and not has_users,
        app_name=settings.APP_NAME,
        app_version=settings.APP_VERSION,
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_first_user(
    user_data: RegisterFirstUser,
    request: Request,
    db: DbWrite,
):
    """Register the first user as admin (only works if no users exist).

    Race-sicher: Wir versuchen das Insert; wenn parallel bereits ein User entstanden ist
    (Unique-Constraint auf username/Anzahl), bricht IntegrityError, und wir liefern 403.
    """
    if not settings.ENABLE_REGISTRATION:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=M("Registrierung ist deaktiviert"),
        )

    user_count = await db.scalar(select(func.count(User.id)))
    if user_count and user_count > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=M("Registrierung nicht mehr möglich – Admin existiert bereits"),
        )

    new_user = User(
        username=user_data.username,
        email=user_data.email,
        hashed_password=hash_password(user_data.password),
        display_name=user_data.display_name,
        role="admin",
        is_active=True,
    )
    db.add(new_user)

    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=M("Benutzername oder E-Mail bereits vergeben"),
        )

    # Doppelt-Prüfung gegen TOCTOU-Lücke (zwischen count() und INSERT könnten zwei Requests durchgerutscht sein):
    # Wenn nun mehr als 1 Admin existiert UND wir nicht der älteste sind, abbrechen.
    final_count = await db.scalar(select(func.count(User.id)))
    if final_count and final_count > 1:
        # Es gab parallel einen anderen Admin – wir behalten den ersten und löschen den eigenen wieder
        await db.delete(new_user)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=M("Registrierung nicht mehr möglich – Admin existiert bereits"),
        )

    await db.commit()
    await db.refresh(new_user)

    # Oeffentliche Basis-URL fuer E-Mail-Links einmalig aus dem Setup-Aufruf uebernehmen
    # (der Admin ruft das Setup selbst ueber seine echte Adresse auf). Danach nur noch
    # ueber Einstellungen -> Profil aenderbar; Reset-Links werden NIE aus dem
    # Host-Header beliebiger Anfragen gebaut. Bei einem Aufruf ueber einen SSH-Tunnel
    # (http://localhost:5380) bleibt sie leer: Reset-Mails und OIDC verlangen sie dann mit klarem Hinweis.
    try:
        existing = await db.scalar(select(SystemSetting.value).where(SystemSetting.key == "app_base_url"))
        if not (existing or "").strip():
            origin = (request.headers.get("origin") or "").strip().rstrip("/")
            if not origin:
                origin = str(request.base_url).rstrip("/")
            if is_loopback_url(origin):
                logger.warning(
                    "Keine App-Basis-URL gesetzt: Das Setup lief ueber %s. Bitte unter Einstellungen -> Profil -> "
                    "Oeffentliche Basis-URL eintragen, sonst werden keine Passwort-Reset-Mails versendet.", origin)
            elif origin.startswith(("http://", "https://")):
                db.add(SystemSetting(key="app_base_url", value=origin))
                await db.commit()
                logger.info("app_base_url beim Setup gesetzt: %s", origin)
    except Exception as exc:  # noqa: BLE001 - Setup darf daran nicht scheitern
        logger.warning("app_base_url konnte beim Setup nicht gesetzt werden: %s", exc)

    logger.info(f"First admin user created: {new_user.username}")

    # Login-Abschluss wie bei jeder Anmeldung (F10 3.4): last_login, Audit LOGIN (method "setup"), Session-Cookie,
    # vollstaendiges User-Objekt (auth_source, must_change_password, ...). Antwortform bleibt {"message", "user"}.
    return await complete_login(
        db, new_user, request, method="setup", status_code=201,
        body_extra={"message": M("Administrator-Account erfolgreich erstellt!")},
    )
