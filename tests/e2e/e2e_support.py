"""Shared guard for the browser tests.

These tests drive a real API and web app, and every track the browser streams is
real traffic. Against the Render deployment that spends its monthly bandwidth, so
the default is a local instance only. The Render host is refused even when a
remote run is explicitly allowed, because a one-off test there is easy to forget
and hard to notice until the quota is gone.
"""

import os
from urllib.parse import urlsplit

E2E_URL_ENV = "AURALITH_E2E_URL"
E2E_PASSWORD_ENV = "AURALITH_E2E_PASSWORD"
REMOTE_OPT_IN_ENV = "AURALITH_E2E_ALLOW_REMOTE"

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def e2e_url() -> str:
    return os.getenv(E2E_URL_ENV, "").strip().rstrip("/")


def e2e_password() -> str:
    return os.getenv(E2E_PASSWORD_ENV, "")


def e2e_skip_reason() -> str | None:
    """Why the browser tests cannot run, or None when the target is safe."""
    url = e2e_url()
    if not url:
        return f"set {E2E_URL_ENV} and {E2E_PASSWORD_ENV} to a local instance"
    if not e2e_password():
        return f"set {E2E_PASSWORD_ENV}"
    host = (urlsplit(url).hostname or "").lower()
    if host.endswith(".onrender.com"):
        return (
            "refusing browser tests against Render: streaming spends the monthly "
            "bandwidth. Run the API locally (docker compose up) and point the tests "
            "at it instead."
        )
    if host not in LOOPBACK_HOSTS and os.getenv(REMOTE_OPT_IN_ENV, "") != "1":
        return (
            f"{host or url} is not a loopback address; set {REMOTE_OPT_IN_ENV}=1 only "
            "for a deliberate one-off remote run"
        )
    return None
