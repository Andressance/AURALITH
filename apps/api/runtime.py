"""Paths, database engine and storage provider, built once at import."""

import logging
import os
import secrets
from pathlib import Path

from apps.api.core.security import build_allowed_origins
from apps.api.infrastructure.database import SQLAlchemyDatabaseProvider
from apps.api.infrastructure.database.failover import mark_failover, resolve_database
from apps.api.infrastructure.database.mirror import DatabaseMirror
from apps.api.infrastructure.storage.factory import build_storage_provider

logger = logging.getLogger(__name__)

BASE_DIR = Path(os.getenv("AURALITH_DATA_DIR", "./data")).resolve()
BASE_DIR.mkdir(parents=True, exist_ok=True)
STORAGE_DIR = Path(os.getenv("AURALITH_STORAGE_DIR", BASE_DIR / "music")).resolve()
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv("AURALITH_DB_URL", f"sqlite:///{BASE_DIR / 'auralith.db'}")
# Optional standby database. The primary still receives every write; the mirror
# copies rows to the standby and, when the primary does not answer at startup
# (an exhausted quota rejects every connection), the API runs on the standby so
# the deploy and the service stay up. Set the interval to 0 to sync only by hand.
DATABASE_STANDBY_URL = os.getenv("AURALITH_DB_STANDBY_URL", "").strip()
DB_MIRROR_INTERVAL_SECONDS = int(os.getenv("AURALITH_DB_MIRROR_INTERVAL_SECONDS", "900"))
DATABASE_PROBE_TIMEOUT_SECONDS = float(os.getenv("AURALITH_DB_PROBE_TIMEOUT_SECONDS", "10"))
DATABASE_STATE = {"active": "primary", "reason": ""}
try:
    _choice = resolve_database(
        DATABASE_URL, DATABASE_STANDBY_URL, DATABASE_PROBE_TIMEOUT_SECONDS
    )
except RuntimeError as error:
    # Keeping the configured primary up lets /api/health report the outage
    # instead of the container dying for a database that may come back.
    logger.error("Database selection failed, using AURALITH_DB_URL as configured: %s", error)
else:
    DATABASE_URL = _choice.url
    DATABASE_STANDBY_URL = _choice.standby_url
    if _choice.failover:
        DATABASE_STATE = {"active": "standby", "reason": _choice.reason}
        logger.warning(
            "Primary database unavailable; running on the standby database: %s",
            _choice.reason,
        )
        if not _choice.sticky:
            try:
                mark_failover(DATABASE_URL, _choice.reason)
            except Exception:  # noqa: BLE001 - the failover still works unrecorded
                logger.exception("Could not record the database failover")
database = SQLAlchemyDatabaseProvider(DATABASE_URL)
engine = database.engine
SessionLocal = database.sessions
storage = build_storage_provider(STORAGE_DIR)

db_mirror = None
if DATABASE_STANDBY_URL:
    try:
        db_mirror = DatabaseMirror(
            database, DATABASE_STANDBY_URL, DB_MIRROR_INTERVAL_SECONDS
        )
    except RuntimeError as error:
        logger.error("Standby database disabled: %s", error)

ALLOWED_ORIGINS = build_allowed_origins(os.getenv("AURALITH_CORS_ORIGINS", ""))
ALLOW_VERCEL_ORIGINS = os.getenv("AURALITH_ALLOW_VERCEL_ORIGINS", "false").lower() == "true"
COOKIE_SECURE = os.getenv("AURALITH_COOKIE_SECURE", "true").lower() == "true"
COOKIE_SAMESITE = os.getenv("AURALITH_COOKIE_SAMESITE", "lax").lower()
if COOKIE_SAMESITE not in {"lax", "strict", "none"}:
    raise RuntimeError("AURALITH_COOKIE_SAMESITE must be lax, strict, or none")
if COOKIE_SAMESITE == "none" and not COOKIE_SECURE:
    raise RuntimeError("AURALITH_COOKIE_SAMESITE=none requires secure cookies")
INSECURE_LOCAL_COOKIES = os.getenv("AURALITH_ALLOW_INSECURE_COOKIES", "false").lower() == "true"
if not COOKIE_SECURE and not INSECURE_LOCAL_COOKIES:
    raise RuntimeError("AURALITH_COOKIE_SECURE=false requires AURALITH_ALLOW_INSECURE_COOKIES=true")

# Media elements (<img>, <audio>) cannot send an Authorization header, and the web
# client runs on another origin, so those URLs carry a short-lived HMAC signature
# instead of the session token. The session token must never appear in a URL.
MEDIA_SECRET = os.getenv("AURALITH_MEDIA_SECRET", "").strip()
if not MEDIA_SECRET:
    MEDIA_SECRET = secrets.token_urlsafe(48)
    logger.warning(
        "AURALITH_MEDIA_SECRET is not set; media URLs will stop working after a restart"
    )
MEDIA_URL_TTL_SECONDS = int(os.getenv("AURALITH_MEDIA_URL_TTL_SECONDS", str(6 * 60 * 60)))
# Playback redirects the browser to a signed storage URL, so audio is downloaded
# straight from Neon or Supabase and never crosses this server. Set it to false
# to stream through the API again.
STORAGE_REDIRECTS = os.getenv("AURALITH_STORAGE_REDIRECTS", "true").strip().lower() != "false"
