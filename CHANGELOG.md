# Changelog

All notable changes to Auralith are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [Unreleased]

### Fixed

- Tables added after the initial Supabase schema (the Alembic version table,
  invitations, hidden tracks, jams, listening history, stats, playlist shares and
  instance settings) were still exposed through PostgREST because only the original
  tables had RLS. A PostgreSQL migration now enables RLS on every public table,
  revokes `anon`, `authenticated` and `PUBLIC`, and removes their default grants for
  future tables, without changing the API's own privileged connection.
- An unsolicited pairing no longer becomes a peer on its own: it waits for the
  instance owner's approval, so a fake instance can only churn the request queue and
  can neither fill the peer table nor evict a legitimate pairing. Accepting is the only
  way to add a peer, and a full table is resolved by removing one, never by churn.
- A database created before Alembic kept the columns it started with, so a deploy that
  had to run on the Supabase standby died with `column users.display_name does not
  exist`: a new migration now adds the tables and columns the models have and the
  database is missing.
- The recorded failover fits `instance_settings.value` again, so a long connection error
  no longer makes the marker insert fail.
- A Supabase standby on the shared pooler no longer fails the deploy when its
  `aws-<n>` cluster index is wrong: `tenant/user ... not found` makes the startup probe
  try the other indexes of the same region instead of giving up.

### Added

- Mobile touch pass: every control in the player, queue, playlist rows, song
  lists, library cards, full-screen player and forms has a target of at least
  44 x 44 px, floating panels clear the taller bottom player and the home
  indicator, and the native `confirm()` boxes are replaced by an accessible
  in-app dialog that traps focus and closes on Escape. The full-screen player
  moves focus inside itself and restores it on close, and play buttons have
  proper labels.
- The player remembers what was playing: queue order, current track, position,
  shuffle and loop mode are stored (ids only, never signed stream URLs) and a
  "Seguir escuchando" card offers to resume after a reload.
- Embedded lyrics: `GET /api/tracks/{id}/lyrics` reads USLT/TXXX tags from MP3
  and LYRICS comments from other formats without any external service, and the
  full-screen player shows them with a "Letra" toggle.
- "Escuchado hace poco" and "Para ti" shelves on the home page, built from this
  account's own listening history (`GET /api/stats/discovery`); hidden tracks
  stay out and recently played tracks are not suggested again.
- The queue panel accepts drag-and-drop reordering of upcoming tracks (the
  playing track and the ones before it never move), with keyboard accessible
  move buttons kept alongside.
- Web CI: a new job installs the web dependencies, runs `npm test` and builds
  the app; `apps/web/package.json` now has a `test` script.
- An automatic "Canciones que me gustan" playlist in the sidebar and playlist
  library, kept in sync with favorites. Queue and favorite actions now give a brief
  animated confirmation after they succeed, with reduced-motion support.
- Public and private playlist visibility. Owners can switch playlists between the
  two states; paired instances can browse a bounded catalogue of public playlists,
  add a read-only reference without becoming friends, refresh it, and stream its
  tracks from the source. Private playlists remain available only through the
  existing explicit shares, and a public reference disappears when refreshed after
  its owner makes the source playlist private.
- Offline copies of remote playlist tracks, when the source owner explicitly enables
  downloads for a public playlist or an individual friend share. The receiver
  validates MP3/FLAC audio, enforces a configurable per-account quota and file cap,
  stores copies through its configured storage provider, and purges them when a
  revocation or disabling playlist update arrives. Public playlist copies are cleaned
  up on refresh; offline copies are served by the receiving instance, not the browser.
- Browser offline playback in the web PWA: each download is also saved in IndexedDB
  (512 MiB local budget) with a "Guardar aquí" action for existing server copies
  and a two-step "Liberar espacio" button. The service worker keeps the app shell and
  hashed assets, and the app restores a saved profile when the API is unreachable so
  stored copies play from a blob URL without a connection.
- `App.svelte` was split by area into `apps/web/src/lib/federation.js`, `jam.js`,
  `uploads.js`, `playlists.js`, `stats.js`, `listening.js` and `playback.js`, each
  with unit tests. The component keeps the reactive state and the markup, so
  behavior and props are unchanged.
- Web CI now runs `npm test` and `npm run build` on every push and pull request.
- Federated jams between accepted remote friends. The host invites a friend using an
  audio-enabled shared playlist; the recipient gets a joinable invitation, can control
  playback and edit the queue, and receives only playlist-scoped metadata. Signed
  requests recheck the friendship and audio share, while the browser streams through
  the existing per-track grants. Remote clients poll room state; local jams keep their
  WebSocket synchronization. Federation protocol version 14 announces
  `federated-jams` and the playlist-scoped `remote-playlist-downloads` capability.
- Federation protocol version 12, which announces public playlist discovery as
  `public-playlists`.
- Remote profiles with per-account privacy: each account chooses whether accepted
  remote friends can open its profile and whether it includes counts of visible
  tracks, playlists and what is shared with that friend. The signed profile endpoint
  requires an accepted friendship, returns no titles, paths or audio, and is asked
  fresh on every open, so switching to private takes effect immediately. The friends
  list now has a "Ver perfil" action and the profile page has the two switches.
- Federation protocol version 10, which announces remote profiles as
  `remote-profiles`.
- Sharing one track or one album with an accepted remote friend: the owner picks a
  track or an album and a friend, and the other instance stores a read-only reference
  with titles, credits and durations only. Opening it asks the source for a fresh
  snapshot, so hidden or deleted tracks disappear without a push. Each track plays
  through the existing short-lived grant and the browser streams it directly from the
  source; nothing is copied. Revoking the share, deleting a track shared on its own,
  blocking or removing the friend, or unpairing the instance stops playback and removes
  the reference, and a deletion of a track revokes only the shares that named it.
- Federation protocol version 9, which announces single-track and single-album sharing
  as `remote-items`.
- Authorized audio from a granted remote library: opening a friend's library can now
  show play per track, but only when the owner turned audio on for that grant. The
  permission is separate from browsing and defaults off, so sharing a catalogue keeps
  its previous meaning. Each track still gets a short-lived grant and the browser
  streams it from the source over HTTP Range; the listener never stores or proxies the
  bytes. Every stream re-checks the library grant, its `allow_audio` switch, the
  accepted friendship and the track's visibility, so turning audio off, revoking the
  grant, hiding or deleting the track, blocking the friend or unpairing stops a token
  that is already alive. The owner toggles it with
  `PATCH /api/remote-library/shares/{share_id}`.
- Federation protocol version 8, which announces library audio as
  `remote-library-audio`; the library detail reports whether the source allows it, so
  the player only offers tracks the source can actually serve.
- Authorized remote audio playback for shared playlists: a listener's instance asks the
  source, with a signed request, for a short-lived grant per track (120 s by default)
  and hands the URL to the browser, which streams directly from the instance that owns
  the audio over HTTP Range. Nothing is copied: the receiver creates no audio file and
  no track row, and never proxies the bytes. Every stream request re-checks the share,
  the per-share `allow_audio` switch, the accepted friendship and the track's membership
  in the playlist, so blocking or removing the friend, revoking the share, deleting the
  playlist or track, or unpairing ends playback immediately instead of waiting for the
  token to expire. Grants are stored only as a SHA-256 digest, are capped per resource
  and in total, expire on a clamped TTL, and their tokens are redacted from the access
  log. The web player adds play per remote track, requests one fresh grant when a token
  expires while paused or seeking, and keeps remote tracks out of favorites, listening
  history and device handoff.
- Federation protocol version 6, which announces the signed audio-grant endpoint and
  the tokenized stream as `remote-audio`.
- An owner can turn audio off for one remote share at share time or later with
  `PATCH /api/playlists/{id}/remote-shares/{share_id}`; the default when sharing is on.
- Remote playlists report whether the source announced audio playback, and the shared
  view says that audio comes from the other instance.
- Read-only remote playlists: an owner shares a playlist with an accepted remote friend
  and the other instance stores a reference with the title, owner, instance and ordered
  track metadata. No audio, storage path or numeric account id crosses the wire. The
  source pushes a fresh snapshot when tracks are added or removed, the receiver can ask
  for a refresh, and revoking the share (or the source answering 404) removes the
  reference instead of leaving stale access. Installing a reference requires an accepted
  remote friendship, so a paired but unrelated instance is refused with 403. Removing or
  blocking the friend, deleting the source playlist and unpairing the instance all
  withdraw the playlists in both directions instead of leaving rows behind.
- Federation protocol version 5, which announces the remote-playlist endpoints as
  `remote-playlists`.
- Federation protocol version 4: an unsolicited pairing waits for the receiving
  owner's approval, announced as `approved-pairing`.
- Pairing is symmetric: adding an instance by URL stores both sides in one step. The
  initiator generates the secret and sends it with a proof, the receiver checks that
  URL against its own discovery document and refuses a claimed id that does not match,
  then signs a request back, so no secret is copied by hand. The manual paste is kept
  as a fallback for an older or unreachable peer, and `AURALITH_PUBLIC_URL` says which
  URL this instance advertises. Removing a pair is propagated, so the other side
  forgets this instance too.
- Federation protocol version 2, announced in `/.well-known/auralith` together with
  `symmetric-pairing` and `signed-unpair`: a peer running only version 1 is now refused
  instead of ending up with a one-sided pair it cannot remove from the other side.
- Remote friends: add an account of a paired instance by `usuario@instancia`, send a
  request, accept or decline it, remove the friend and block or unblock across
  instances. Each account gets an opaque `federation_key`, and requests carry only that
  key and the username its owner shows, never a numeric id. Blocks hold on both sides
  even if one instance is offline, and only paired instances can call the signed
  endpoints. Being friends still grants no access to a library or a playlist.
- Federation protocol version 3, which announces the remote-friends endpoints.
- A federation suite with two real instances (`tests/test_federation_live.py`): two
  uvicorn processes with separate databases and storage on loopback, so pairing,
  signatures, replay refusal, private instances and unpairing are tested over real
  sockets. It never touches a deployment; `AURALITH_FEDERATION_LIVE=0` skips it, and
  the loopback allowance only applies to a development instance that lists the exact
  origins.
- Local friends: send, accept, decline and cancel requests by username, remove a friend
  and block or unblock an account. A blocked account cannot send new requests back, and
  blocking revokes every playlist share between the pair in both directions, and neither
  side can share a playlist with the other while the block lasts. Friendships are mutual
  and local to the instance.
- Share a playlist with a friend in one click from the share panel, reusing the existing
  viewer/editor shares; a non-friend is refused with 403 and removing the friend leaves
  already-granted playlist access untouched.
- The owner chooses from the profile whether the instance is private or federated. A private
  instance answers 404 to `/.well-known/auralith` and refuses signed requests, so a stranger
  cannot even learn its id; the choice is stored and overrides
  `AURALITH_FEDERATION_ENABLED`, which is only the starting value.
- The federation card in the profile shows the instance identity and the paired instances,
  pairs with another instance by URL and removes it. The pairing secret is shown once.
- Uploads are judged by their content: an ID3 tag over arbitrary bytes, a frame header
  without audio behind it, or a file whose real container does not match its extension are
  refused with 400 instead of reaching storage or becoming a zero-duration track.
- Federation foundation (V2): an instance publishes its identity at
  `GET /.well-known/auralith`, pairs with another instance by URL with a secret that is
  shown once, and accepts HMAC-signed requests that are refused when stale or replayed.
  `AURALITH_FEDERATION_ENABLED` keeps it off by default; remote friends and remote
  libraries are not implemented yet.
- Full-screen now-playing view in the style of a streaming app: large artwork, scrubable
  progress with elapsed and remaining time, transport controls, favorites, volume and a
  shortcut to the artist. It opens from the mini player and closes by pulling it down.
- Grouped search: artists, albums and songs in one result page, with instant filtering of
  the library instead of a flat track list.
- Artist page built from library metadata: popular songs by local play count, albums that
  expand into their track list, and every song of the artist.
- Listening statistics per account: each playback session is stored with its listened
  seconds and date, so minutes are real playback time and not the length of the file.
- "Wrapped": a yearly summary with total minutes, top artists and their minutes, most
  played song and albums, and a month-by-month chart, reachable from the sidebar and at
  `/wrapped`.
- Editable statistics dashboard at `/stats`: period switch (year, month, all time),
  totals, and widgets that can be added, renamed, reordered and removed. Chart types are
  bars, columns, donut, ranked list and a big number, over hours of the day, weekdays,
  months, artists, songs, albums and genres, by minutes or plays.
- `GET /api/stats/overview` exposes those breakdowns; the dashboard layout is stored per
  account in `stats_dashboards` and defaults are restored with one click.
- The listening history can be exported as CSV and trimmed from the profile page: older
  than 90 days, older than a year, or everything. `GET /api/stats/plays/export` and
  `DELETE /api/stats/plays` back those buttons.
- Library storage can be split between quotas: `AURALITH_STORAGE_MODE=balance` sends each
  new song to the backend holding the fewest songs instead of copying it to all of them,
  so storage and playback bandwidth are shared between Neon and Supabase. A full backend
  is skipped and the next one takes the upload. Reads still fall back to every backend.
- `GET /api/maintenance/storage/usage` reports how the library is split and
  `POST /api/maintenance/storage/move?count=20` moves songs from the busiest backend to
  the emptiest one, verifying each copy before deleting the old one.
- Optional standby database with `AURALITH_DB_STANDBY_URL`: every table is copied to a
  second PostgreSQL (rows inserted, updated and removed to match), on a timer and on
  `POST /api/maintenance/db/sync`. The container applies the migrations to the standby at
  startup too, and an unreachable standby only logs a warning.
- The API fails over to the standby by itself: when the primary does not answer at
  startup (a database that exhausted its plan quota rejects every connection), the
  migrations run on the standby and the API starts on it, so the deploy no longer fails
  and accounts and sessions stay reachable. Probes are capped by
  `AURALITH_DB_PROBE_TIMEOUT_SECONDS`, the failover is recorded in the standby so a
  restart does not switch back to a stale primary, and
  `GET`/`DELETE /api/maintenance/db/failover` report it and clear it once the new rows
  have been copied back.
- The owner picks between **copies** (every song on every backend) and a **split**
  library from Profile → Storage, with no Render redeploy: the choice is stored in
  `instance_settings`, applied to the running API at once and restored on startup.
  `GET`/`POST /api/maintenance/storage/settings` back the buttons, and
  `AURALITH_STORAGE_MODE` is only the initial default.
- `tracks.storage_provider` records which quota holds each file.
- Playback leaves the server: `GET /api/tracks/{id}/stream` answers `302` to a signed
  storage URL when the backend can sign one (Neon's S3 endpoint, Supabase Storage), so the
  browser downloads the audio straight from the backend and the API spends no bandwidth on
  it. The HMAC media signature is still required, a backend that cannot sign or confirm the
  file falls back to streaming through the API, and `AURALITH_STORAGE_REDIRECTS=false`
  disables the redirect.

### Fixed

- Selecting a playlist while a search was active kept showing the search results; the
  playlist now opens and the search is cleared.

### Notes

- Listening statistics start with the first playback after this release; past plays are
  not reconstructed.
- Browser tests only run against a local instance: a non-loopback target is skipped
  unless `AURALITH_E2E_ALLOW_REMOTE=1`, and the Render host is always refused, so a test
  run cannot spend the deployment's monthly bandwidth.

## [1.3.0] — 2026-11-25

### Added

- Devices: signed-in browsers of one account see each other. Only one device plays at a
  time, and a device can control another one or take over its playback.
- Media Session controls (play, pause, previous, next, seek) with playback state and
  position, so Windows shows them for an installed app.
- Browser test of the jam flow in `tests/e2e`, skipped unless its environment is set.

### Changed

- The web frontend is split into components (`apps/web/src/components`) with no change in behaviour.
- Jams broadcast the full state after every change, so the queue never drifts.
- Play buttons inside a jam set the jam's track for every member.
- The jam library lists the whole collection with search; tracks can be queued as next
  and the queue can be reordered.
- A track that ends advances the jam once, not once per member.

### Fixed

- Uploads failed on Windows: mutagen could not reopen the temporary file.
- Uploads of files without ID3 tags lost their duration.
- Library action buttons overlapped the selection checkbox.
- The desktop app opened no window on some machines: GPU acceleration is off, a second
  launch focuses the open window, and a crashed renderer reloads.
- The desktop app now uses its own icon in the window, the executable and the installer.

## [1.2.0] — 2026-11-25

### Added

- Jams: create a room, share its six-character code and listen to the same track at
  the same time with other accounts of the instance.
- Real-time state over WebSocket: playback changes, participants and queue updates
  reach every listener, with a REST snapshot for late joiners and page reloads.
- Anyone in the jam can play, pause, skip and queue tracks; the queue shows who added
  each track and the host can end the jam.
- The jam is remembered locally, so reloading the page rejoins it.

### Security

- A jam is invisible until you join it: reading, controlling and queueing all require
  membership, and sockets authenticate before receiving anything.
- The WebSocket handshake uses the session token; rooms are keyed by the jam code and
  a bad token closes the socket with 4401.

## [1.1.0] — 2026-11-25

### Added

- Two share levels for playlists: read-only and collaborative editing, switchable per
  person from the share panel.
- Collaborators can add and remove tracks of a shared playlist; the owner keeps the
  title, the cover and access management.
- Shared playlists can be kept in or removed from your library, and the library
  sidebar only lists the ones you saved.
- Playlist cards show the author and whether you collaborate on them.

## [1.0.0] — 2026-11-25

First stable release: a self-hosted personal music cloud for one owner and the
people they invite.

### Accounts and security

- Owner bootstrap with a strong-password policy and single-use invitations.
- Argon2 password hashes, HTTP-only session cookies and bearer tokens.
- Session rotation on password change, expiring sessions and login rate limiting.
- HMAC-signed media URLs so `<audio>` and `<img>` work without exposing the session token.
- Restricted CORS, real client IP behind trusted proxies, private per-user data.

### Library

- MP3 and FLAC uploads with header validation, Mutagen metadata and SHA-256 deduplication.
- Embedded artwork normalised to 512 px WebP, reusable as playlist covers.
- Instance-wide catalog with per-user hidden tracks, favorites and search.
- Playlists with ordering, custom covers and drag and drop.
- CSV playlist import with exact/approximate matching and a manual review report.
- Explicit, revocable playlist sharing between accounts of the same instance.

### Playback

- Range-based streaming with seek, signed URLs and cache headers.
- Queue, shuffle, repeat and Media Session (lock screen controls).
- Global persistent player and responsive layout for desktop and mobile.

### Storage and deployment

- Pluggable storage: local filesystem, Supabase Storage, any S3-compatible bucket
  and Google Drive (user OAuth, HTTP Range reads).
- Several backends at once: writes are replicated, reads fall back when one is
  unavailable, and `AURALITH_STORAGE_MIRROR=false` writes only to the first healthy
  provider.
- Alembic migrations applied on container start; a single Dockerfile supports both
  build contexts (repository root and `apps/api`).
- ZIP backup of SQLite plus local storage, with a consistent SQLite snapshot.
- Installable PWA with an offline app shell.
- CI runs pyflakes, the test suite and both Docker builds.

### Known limitations

- Playlist sharing is read-only with a single access level; per-library privacy and
  finer permissions are V1.5.
- Backup and restore require SQLite plus a single local storage provider.
- Google Drive is verified against a simulated API; a live account may reveal quota
  or permission differences.
- Federation, friends, statistics and downloads are out of scope for V1.
