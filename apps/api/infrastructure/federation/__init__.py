"""Federation foundation: instance identity, discovery, signed requests.

``identity``  who this instance is, and the secret that proves it.
``discovery`` reads another instance's public identity without becoming an SSRF proxy.
``signing``   signs and verifies requests, and refuses replayed nonces.

Remote friends, remote playlists and anything that reads another instance's
library are not part of this layer yet.
"""

from . import discovery, identity, signing

__all__ = ["discovery", "identity", "signing"]
