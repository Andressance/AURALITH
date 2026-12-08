"""Auralith API application: middleware, error handling and route wiring.

Routes live in apps/api/routers/, shared helpers in deps.py, media.py, serializers.py,
accounts.py and runtime.py, and the ORM models in models.py.
"""

import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import (
    OperationalError,
    SQLAlchemyError,
    TimeoutError as DatabaseTimeoutError,
)

from apps.api.accounts import bootstrap_owner
from apps.api.core.security import (
    get_client_ip,
    is_allowed_origin,
    SlidingWindowRateLimiter,
)
from apps.api.routers import (
    auth,
    devices,
    favorites,
    federation,
    federation_audio,
    federation_friends,
    federation_items,
    federation_jams,
    federation_library,
    federation_profiles,
    federation_playlists,
    friends,
    health,
    item_shares,
    jams,
    maintenance,
    offline_downloads,
    playlists,
    remote_items,
    remote_jams,
    remote_library,
    remote_playlists,
    stats,
    tracks,
    users,
)
from apps.api.infrastructure.federation import outbox as federation_outbox
from apps.api.infrastructure.federation.audio import AccessLogFilter
from apps.api.instance_settings import STORAGE_MODE_KEY, get_setting
from apps.api.models import Track
from apps.api.runtime import (
    ALLOWED_ORIGINS,
    ALLOW_VERCEL_ORIGINS,
    SessionLocal,
    db_mirror,
    storage,
)

logger = logging.getLogger(__name__)
# A granted audio URL is a bearer capability and travels in the path, so the
# access log must not keep a working copy of it.
logging.getLogger("uvicorn.access").addFilter(AccessLogFilter())

try:
    with SessionLocal() as db:
        bootstrap_owner(db)
except OperationalError as error:
    raise RuntimeError(
        "The database schema is missing or out of date. "
        "Run 'alembic upgrade head' before starting the API."
    ) from error


def seed_storage_usage() -> None:
    """Resume balanced storage from what is already stored, not from zero."""
    seed = getattr(storage, "seed", None)
    if not callable(seed):
        return
    try:
        with SessionLocal() as db:
            rows = db.execute(
                select(Track.storage_provider, func.count(Track.id))
                .where(Track.storage_provider.isnot(None))
                .group_by(Track.storage_provider)
            ).all()
    except SQLAlchemyError:
        # Older schema without the column: the next uploads create it with alembic.
        logger.warning("Could not read storage usage from the database yet")
        return
    seed({label: count for label, count in rows})


def apply_stored_storage_mode() -> None:
    """Keep the mode the owner chose, even after a restart or a redeploy."""
    set_mode = getattr(storage, "set_mode", None)
    if not callable(set_mode):
        return
    try:
        with SessionLocal() as db:
            stored = get_setting(db, STORAGE_MODE_KEY)
    except SQLAlchemyError:
        # A preference must never stop the API from starting.
        return
    if not stored:
        return
    try:
        set_mode(stored)
    except RuntimeError as error:
        logger.warning("Ignoring stored storage mode: %s", error)


seed_storage_usage()
apply_stored_storage_mode()
if db_mirror is not None:
    db_mirror.start()

# Failed federation deliveries are retried in the background, in order per peer.
# An interval of 0 disables the worker (the live test suite drives it by hand).
federation_outbox.start_worker()

app = FastAPI(
    title="Auralith",
    version="1.3.0",
    docs_url=None if os.getenv("AURALITH_ENV", "production").lower() != "development" else "/docs",
    redoc_url=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_origin_regex=(
        r"https://([a-zA-Z0-9-]+\.)*vercel\.app"
        if ALLOW_VERCEL_ORIGINS
        else None
    ),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    # The backup download reads the server-chosen file name from this header.
    expose_headers=["Content-Disposition"],
)
request_rate_limiter = SlidingWindowRateLimiter()
# One address may make this many API requests a minute. Configurable so a
# test instance can run its whole two-server suite from loopback; production
# keeps the default.
DEFAULT_REQUEST_LIMIT = 300
REQUEST_LIMIT_ENV = "AURALITH_RATE_LIMIT_PER_MINUTE"


def _request_limit() -> int:
    try:
        value = int(os.getenv(REQUEST_LIMIT_ENV, str(DEFAULT_REQUEST_LIMIT)))
    except ValueError:
        return DEFAULT_REQUEST_LIMIT
    return max(1, value)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    client_ip = get_client_ip(request)
    retry_after = request_rate_limiter.check(
        f"api:{client_ip}", limit=_request_limit(), window_seconds=60
    )
    if retry_after:
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests"},
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        fetch_site = request.headers.get("sec-fetch-site", "").lower()
        if fetch_site == "cross-site" and not origin:
            return JSONResponse(status_code=403, content={"detail": "Cross-origin request rejected"})
        if origin:
            if not is_allowed_origin(origin, ALLOWED_ORIGINS):
                return JSONResponse(status_code=403, content={"detail": "Cross-origin request rejected"})
    response = await call_next(request)
    origin = request.headers.get("origin")
    if origin and is_allowed_origin(origin, ALLOWED_ORIGINS):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Vary"] = "Origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'"
    if "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    if request.url.scheme == "https" or os.getenv("AURALITH_ENV", "production").lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(DatabaseTimeoutError)
async def database_pool_timeout(request: Request, error: DatabaseTimeoutError):
    logger.error("Database connection pool exhausted: %s", error)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database is busy, retry shortly"},
        headers={"Retry-After": "5"},
    )


app.include_router(health.router)
app.include_router(federation.router)
app.include_router(federation_audio.router)
app.include_router(federation_friends.router)
app.include_router(federation_items.router)
app.include_router(federation_jams.router)
app.include_router(federation_library.router)
app.include_router(federation_profiles.router)
app.include_router(federation_playlists.router)
app.include_router(friends.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(tracks.router)
app.include_router(playlists.router)
app.include_router(remote_library.router)
app.include_router(remote_playlists.router)
app.include_router(offline_downloads.router)
app.include_router(jams.router)
app.include_router(remote_jams.router)
app.include_router(devices.router)
app.include_router(favorites.router)
app.include_router(item_shares.router)
app.include_router(remote_items.router)
app.include_router(stats.router)
app.include_router(maintenance.router)
