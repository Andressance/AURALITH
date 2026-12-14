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
- Remote audio playback uses short-lived grants bound to one listener, one playlist
  and one track. Only the token's SHA-256 digest is stored, uses and rows are capped,
  every Range request re-checks the share, the per-share audio switch, the accepted
  friendship and playlist membership, the endpoint never redirects to a long-lived
  storage URL, and granted tokens are redacted from the access log.
- Offline copies are limited to remote playlist tracks whose owner explicitly allows
  downloads. The source rechecks that permission before issuing a grant; the receiver
  caps downloads at 100 MiB per file, validates the audio format, and enforces a
  per-account quota (1 GiB by default). Copies are stored by the receiver's configured
  storage provider and purged when a revocation or playlist update disabling downloads
  reaches it. Public playlists do not notify each subscriber individually, so those
  copies are purged on refresh; an offline peer can retain a copy until it reconnects.
- ZIP restore validates member paths and caps uncompressed size at 1 GB.
- Supabase Storage buckets are private, and every public application table has RLS enabled with `anon`, `authenticated` and `PUBLIC` access revoked (the API uses its own privileged database connection). Default privileges stop new tables and sequences from being exposed to browser roles, and storage URLs are not used as public redirects.

## Account and library access

The music catalog is shared within an Auralith instance: authenticated guest accounts can play visible catalog tracks, while playlists, favorites, and hidden-track preferences are account-specific. Only the owner can manage accounts and permanently delete catalog tracks. Private object storage is never exposed directly; API routes authorize access before serving media.

## Deployment requirements

- Set a strong `AURALITH_OWNER_PASSWORD`.
- Serve the app over HTTPS and keep `AURALITH_COOKIE_SECURE=true`.
- Set `AURALITH_CORS_ORIGINS` to exact frontend origins. Keep `AURALITH_ALLOW_VERCEL_ORIGINS` unset or `false` in production.
- Set `AURALITH_TRUSTED_PROXIES` to the reverse proxy's own IPs/CIDRs. Loopback and private ranges are trusted by default so `X-Forwarded-For` works behind Render; only trust proxies that sanitize/append `X-Forwarded-For`.
- Set `AURALITH_MEDIA_SECRET` to a stable random value (Render's `generateValue` does this) so signed media URLs survive restarts. Session tokens are never accepted from query parameters.
- Set `AURALITH_PUBLIC_URL` to the exact URL peers use to reach this instance. Remote
  audio grants are built from it, and the receiving instance refuses a stream URL whose
  host and port are not the paired instance's own, so an inconsistent value breaks
  playback instead of widening it.
- Access logs may still contain signed media URLs; they expire after `AURALITH_MEDIA_URL_TTL_SECONDS` (six hours by default).
- Never expose `SUPABASE_SECRET_KEY`, deprecated `SUPABASE_SERVICE_ROLE_KEY`, or cloud-storage credentials to frontend code.
- Use a TLS reverse proxy or platform HTTPS endpoint. Put volumetric DDoS protection and edge-level request limits at the hosting provider/CDN; the in-process limiter cannot absorb network floods and is not shared across replicas.
- Back up the database and music storage.
- Keep the PostgreSQL RLS migration applied after schema changes. The API applies it at the head of its migrations; a manually managed Supabase database must also run `supabase/migrations/202612080001_enable_rls_all_public_tables.sql` and `supabase/migrations/202612140001_lock_public_sequences_and_routines.sql`, the second one as `postgres` so it can change `supabase_admin`'s default privileges.

## Known limitations before public release

- Login and API rate limits are process-local. Multi-worker or multi-replica deployments need a shared limiter or equivalent edge policy.
- Audio metadata parsing still runs in the API process. Heavy antivirus scanning, sandboxing, transcoding, and a dedicated bounded job queue are not MVP requirements and are not implemented.
- Media URLs carry an HMAC signature bound to the user ID and an expiry instead of a session token. Rotating `AURALITH_MEDIA_SECRET` invalidates outstanding links, and a copied link stays usable until it expires.
- The application-level limits cannot replace provider-level DDoS protection or reverse-proxy body-size limits.
- No antivirus scan is performed. Format checks and streaming do not prove that media is harmless.
- Local friends require an accepted request in both directions and are instance-local. Friendship grants no automatic library, track or playlist access: playlists are shared one at a time and a remote library only after an explicit per-friend grant. Blocking an account refuses new requests, hides the pair from each other and revokes the playlist and library access between them in both directions; while the block lasts neither account can share a playlist with the other, including by username.
- Federation covers instance identity, discovery, symmetric pairing, signed requests, unpairing, instance moderation, remote friends, public playlist discovery and search, read-only remote playlist metadata, opt-in read-only remote libraries and authorized remote audio behind `AURALITH_FEDERATION_ENABLED` (off by default). Google Drive/Dropbox archival storage and automatic media replication are not implemented.
- Federated jams are opt-in per invitation: the host must invite an accepted remote friend using a playlist already shared with audio enabled. Signed state/control requests recheck the friendship and playlist share, and remote controls can only select tracks from that playlist. Remote audio still uses per-track grants; paired-instance secrets are never sent to the browser. Remote clients poll signed state about every 1.8 seconds; this is less immediate than the local WebSocket jam.
- Federated track search only queries tracks present in public playlists on compatible paired instances. It does not search private playlists or remote libraries. Results are grouped by ISRC or normalized title and artist; the displayed milliseconds measure query response latency, not audio bandwidth.
- Remote playlists exchange metadata only: title, owner, instance and ordered track fields (title, artist, album, duration, genre). No audio, file path or storage URL is sent, and the receiver stores a reference it cannot write to. Installing a reference requires an accepted remote friendship; a paired but unrelated instance is refused, and a source only answers a refresh while its own share row exists. Revocation deletes the reference and a source that answers 404 removes it, so losing access does not leave a readable cache behind. Removing or blocking the friend purges both directions on both instances, and deleting a playlist or unpairing the instance drops the references too.
- Remote friendships address an account by an opaque `federation_key`, never by a numeric id or a username that could be re-registered, and only a paired instance can call the signed endpoints. A block is stored on both sides, holds locally even when the other instance is offline, and is cleared when the blocker unblocks. A lookup reveals to a paired instance whether an exact username exists here, which is the minimum a friend request needs; it never exposes libraries or playlists. Being paired or being friends never grants automatic access; every remote resource checks its own permission.
- A remote library is opt-in per friend and never copied: the granting instance stores only the permission, the friend's instance stores only a reference, and the track list is fetched from the source on every open. The source answers only while the grant and the accepted friendship both exist, leaves out tracks its owner hid, and sends only titles, credits, year, genre and duration, never audio, a file name or a storage path. Audio is a second, separate opt-in on the same grant (`allow_audio`, off by default): when it is on, each track still needs its own short-lived grant, and every stream re-checks the grant, the switch, the friendship and the track's visibility. Turning audio off, revoking the grant, hiding or deleting the track, removing or blocking the friend, and unpairing the instance delete both halves and stop a token that is already alive; a fetch or stream after revocation answers 404.

- A remote profile is visible only to an accepted remote friend, and only while
  its owner keeps the profile visible; the default is visible to friends with
  statistics off. The signed endpoint returns the display name, username and, when
  enabled, four counts (visible tracks, playlists and items shared with that
  friend); it never returns track or playlist names, file names, storage paths,
  listening history or audio. Private profiles answer 403, the receiver stores
  nothing, and every open asks the source again, so a privacy change is immediate.
- A single track or album can be shared on its own with one accepted remote friend. The receiver stores the metadata snapshot, never the audio, a file name or a storage path, and asks the source for a fresh snapshot whenever the item is opened. Albums are matched by the same display name and artist the library groups by, and the owner's hidden tracks are excluded. Every stream re-checks the share, the accepted friendship and the track's membership (including an album match), so revoking the share, deleting a track shared on its own, blocking or removing the friend, or unpairing stops a token that is already alive.
- Remote audio is a capability, not a copy: the instance that owns a track issues a
  short-lived grant (120 s by default) for one listener, one playlist and one track, and
  the listener's browser streams the bytes directly from it over HTTP Range. Every
  request revalidates the permission, so blocking or removing the friend, revoking the
  share, turning its audio off, deleting the playlist or track, or unpairing ends
  playback immediately instead of at the end of the token's life. The same design does
  not, and cannot, stop a listener from recording what they can already hear, nor a
  copied URL from working until it expires: there is no DRM. The source's outbound
  bandwidth is consumed by its friends' playback, bounded per grant, per listener and
  per minute.
- Offline downloads currently cover remote playlists only, not remote libraries,
  individually shared items, or federated search results. The stored copy is available
  through the receiving instance; it is not downloaded to the browser or a mobile
  device. Configure `AURALITH_OFFLINE_QUOTA_BYTES` and
  `AURALITH_OFFLINE_MAX_FILE_BYTES` to set the per-account quota and file cap (the cap
  cannot exceed 100 MiB). Revocation cleanup depends on the receiver getting the signed
  update or refreshing a public playlist.
- Federated jams currently synchronize a single host room and one explicitly shared
  playlist at a time. Remote clients poll the host instead of holding a cross-instance
  WebSocket, so latency depends on network and polling interval. The invite is scoped
  to one accepted friend; an unpaired or non-friend instance cannot join, and audio
  access still depends on the underlying playlist share remaining enabled.
- Genre enrichment through MusicBrainz is opt-in and disabled by default. When enabled
  for uploads, or explicitly requested for a track, the API sends only the artist name
  to MusicBrainz; it never sends audio, track titles, file names or storage paths.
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
