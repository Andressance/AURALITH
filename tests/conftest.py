"""Shared test isolation.

The whole suite talks to the app from one fake peer address, so the production
limit of 300 requests per minute per client would otherwise count every test's
requests together and a later file could be refused for work an earlier file
did. Each test starts with an empty window; production behaviour is unchanged.
"""

import pytest


@pytest.fixture(autouse=True)
def reset_request_rate_limiter():
    # Imported here so each test module sets its environment before the app loads.
    from apps.api.app import request_rate_limiter

    request_rate_limiter.attempts.clear()
    yield
