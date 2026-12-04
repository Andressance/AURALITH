"""Wire contract for remote friendships, and how a signed request is delivered.

Both instances speak the same five paths. A request carries only the opaque
federation key of the account it targets and of the sender, plus the username the
sender chose to show, so no local numeric id ever leaves the database. Every call
is signed with the pair's secret and refused by the receiver unless the sender is
a paired instance.
"""

from apps.api.infrastructure.federation import client, identity

LOOKUP_PATH = "/api/federation/friends/lookup"
REQUEST_PATH = "/api/federation/friends/requests"
RESPOND_PATH = "/api/federation/friends/respond"
REMOVE_PATH = "/api/federation/friends/remove"
BLOCK_PATH = "/api/federation/friends/block"

MAX_USERNAME_LENGTH = 63


class RemoteDeliveryError(Exception):
    """The other instance could not be reached or refused the request."""


def deliver(db, remote, path: str, payload: dict) -> tuple[int, dict]:
    """Send a signed request to a paired instance and return its answer."""
    if not remote.secret:
        raise RemoteDeliveryError("That instance has no shared secret")
    try:
        return client.post_signed(
            remote.base_url,
            path,
            payload,
            remote.secret,
            identity.instance_id(db),
        )
    except client.FederationClientError as error:
        raise RemoteDeliveryError(str(error)) from error
