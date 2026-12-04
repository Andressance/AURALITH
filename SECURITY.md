# Security

Auralith is under active development. Report vulnerabilities privately to the repository maintainer instead of opening a public issue.

## MVP controls currently implemented

- Argon2id password hashing and strong owner-password validation at startup.
- Twelve-hour sessions with HTTP-only cookies and an optional bearer token for cross-origin API requests. Media elements authenticate with short-lived HMAC-signed URLs, never with the session token.
- Login throttling (5 attempts per 15 minutes per client address) and an API-wide limit (300 requests per minute per address).
- In-memory rate-limit state with bounded key counts. Limits apply per API process and are not DDoS protection.
- Forwarded client addresses are used only when the immediate peer belongs to `AURALITH_TRUSTED_PROXIES` (private ranges are trusted by default because Render terminates TLS on a private proxy); otherwise the socket peer is used.
- Exact CORS origin allowlist by default. `AURALITH_ALLOW_VERCEL_ORIGINS=true` opts into any Vercel subdomain and should be avoided for production.
- Origin checks for mutations, a Fetch Metadata check for cross-site mutations without an Origin header, and security response headers.
- MP3/FLAC extension and signature checks, SHA-256 deduplication, bounded metadata fields, and a 100 MB audio-file limit.
- Artwork processing has size/dimension limits and a single processing slot.
- CSV import is limited to 2 MB and 500 rows; only exact matches are added automatically. Approximate/ambiguous matches require confirmation.
- HTTP Range validation for audio streaming.
- ZIP restore validates member paths and caps uncompressed size at 1 GB.
- Supabase Storage buckets are private, public REST access is revoked by RLS, and storage URLs are not used as public redirects.

## Account and library access

The music catalog is shared within an Auralith instance: authenticated guest accounts can play visible catalog tracks, while playlists, favorites, and hidden-track preferences are account-specific. Only the owner can manage accounts and permanently delete catalog tracks. Private object storage is never exposed directly; API routes authorize access before serving media.

## Deployment requirements

- Set a strong `AURALITH_OWNER_PASSWORD`.
- Serve the app over HTTPS and keep `AURALITH_COOKIE_SECURE=true`.
- Set `AURALITH_CORS_ORIGINS` to exact frontend origins. Keep `AURALITH_ALLOW_VERCEL_ORIGINS` unset or `false` in production.
- Set `AURALITH_TRUSTED_PROXIES` to the reverse proxy's own IPs/CIDRs. Loopback and private ranges are trusted by default so `X-Forwarded-For` works behind Render; only trust proxies that sanitize/append `X-Forwarded-For`.
- Set `AURALITH_MEDIA_SECRET` to a stable random value (Render's `generateValue` does this) so signed media URLs survive restarts. Session tokens are never accepted from query parameters.
- Access logs may still contain signed media URLs; they expire after `AURALITH_MEDIA_URL_TTL_SECONDS` (six hours by default).
- Never expose `SUPABASE_SECRET_KEY`, deprecated `SUPABASE_SERVICE_ROLE_KEY`, or cloud-storage credentials to frontend code.
- Use a TLS reverse proxy or platform HTTPS endpoint. Put volumetric DDoS protection and edge-level request limits at the hosting provider/CDN; the in-process limiter cannot absorb network floods and is not shared across replicas.
- Back up the database and music storage.

## Known limitations before public release

- Login and API rate limits are process-local. Multi-worker or multi-replica deployments need a shared limiter or equivalent edge policy.
- Audio metadata parsing still runs in the API process. Heavy antivirus scanning, sandboxing, transcoding, and a dedicated bounded job queue are not MVP requirements and are not implemented.
- Media URLs carry an HMAC signature bound to the user ID and an expiry instead of a session token. Rotating `AURALITH_MEDIA_SECRET` invalidates outstanding links, and a copied link stays usable until it expires.
- The application-level limits cannot replace provider-level DDoS protection or reverse-proxy body-size limits.
- No antivirus scan is performed. Format checks and streaming do not prove that media is harmless.
- Local friends require an accepted request in both directions and are instance-local. Friendship grants no library, track or playlist access: playlists are still shared one at a time through the existing share rows, and blocking an account refuses new requests, hides the pair from each other and revokes the playlist shares between them in both directions; while the block lasts neither account can share a playlist with the other, including by username.
- Federation covers instance identity, discovery, symmetric pairing, signed requests, unpairing, remote friends and read-only remote playlist metadata behind `AURALITH_FEDERATION_ENABLED` (off by default). Remote-media authorization, Google Drive/Dropbox archival storage, and automatic media replication are not implemented.
- Remote playlists exchange metadata only: title, owner, instance and ordered track fields (title, artist, album, duration, genre). No audio, file path or storage URL is sent, and the receiver stores a reference it cannot write to. Installing a reference requires an accepted remote friendship; a paired but unrelated instance is refused, and a source only answers a refresh while its own share row exists. Revocation deletes the reference and a source that answers 404 removes it, so losing access does not leave a readable cache behind. Removing or blocking the friend purges both directions on both instances, and deleting a playlist or unpairing the instance drops the references too.
- Remote friendships address an account by an opaque `federation_key`, never by a numeric id or a username that could be re-registered, and only a paired instance can call the signed endpoints. A block is stored on both sides, holds locally even when the other instance is offline, and is cleared when the blocker unblocks. A lookup reveals to a paired instance whether an exact username exists here, which is the minimum a friend request needs; it never exposes libraries or playlists. Being paired never grants access to a library; every future remote resource must check its own permissions.
- Pairing is unauthenticated by nature, because there is no shared secret yet. The receiver resolves the sender's own discovery document and requires the claimed instance id to match it, checks a timestamped HMAC proof over that id, its URL and a nonce, and then queues the request for the owner's approval; proving possession of a self-chosen secret cannot distinguish a real instance from a fake one, so only the owner's consent turns a request into a peer. Until then the requester cannot sign requests and is not counted in the peer table. The queue is limited per source address and in total, a source replaces only its own oldest request, and no request can evict or replace an accepted peer, so churn cannot displace a legitimate pairing. Requests are also limited to 10 per minute per client address. The loopback test allowance only exists for `AURALITH_ENV=development` with the exact origins listed in `AURALITH_FEDERATION_TEST_HOSTS`, so production still refuses plain HTTP and private addresses.

## Dependency and release verification

Run before release:

```bash
python -m pytest -p no:asyncio -q
python -m pip_audit
python -m pip check
cd apps/web && npm audit --omit=dev && npm run build
docker compose config
```
