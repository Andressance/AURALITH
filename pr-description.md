# Security audit fixes: CSP, login throttle, generic 500s, capture perms, Go toolchain

Patches in `artex-security-fixes/` (4 commits on top of `BaaRai/ARTEX` `a706a9a`). Apply with `git am artex-security-fixes/*.patch` and open the PR to `BaaRai/ARTEX:main`.

## What changes

- **Full CSP for the console and API** (`server/security_headers.go`): `default-src 'self'`, `script-src 'self' 'unsafe-inline'`, `style-src 'self' 'unsafe-inline'`, `img-src`, `font-src`, `connect-src 'self'`, `media-src`, `worker-src`, `frame-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`, `frame-ancestors 'self'`. The Next static export needs inline scripts for hydration; every other source stays same-origin. `TestSharedHeadersEverywhere` follows the new value.
- **Per-account login throttle** (`server/login_limit.go`, `server/auth.go`): a delay that grows with consecutive failures for the same account name, independent of the IP limit. It never locks the operator out and the name is hashed before it goes into the map.
- **Generic 500 replies** (`writeInternalErr(w, r, err)`): the client gets `{"error":"internal error"}`, the server log gets `[api] internal error: <METHOD> <path>: <detail>`. Covers the 260 literal sites, the 23 `http.StatusInternalServerError` sites that the first replace missed, and 5 sites using `getErr/listErr/sourceErr/nodeErr/edgeErr`. Typed 4xx branches (400/404/409/422/502) keep their messages, and `safeFSErr` stays.
- **Capture archive permissions** (`traffic/archive.go`): archived blobs are written 0600 and their directories 0700.
- **Extension**: the capture extension only accepts an https URL or loopback (`extension/background.js`, `extension/popup.js`).
- **CORS**: `PATCH` is in the allowed method list.
- **`.env.example`**: no default database password.
- **`go.mod`**: `toolchain go1.26.12`, which fixes five standard-library vulnerabilities reachable from `net/http` and `mime/multipart` (verified with `govulncheck -mode=binary`: 5 → 0).
- **Docs**: `CONTRIBUTING.md` now explains how to run the Go suite (`ARTEX_PG_DSN` plus a PostgreSQL with `scram-sha-256`), and `docs/go-test-isolation.md` points to it.

## Tests

- `go build ./server ./cmd/artex`, `go vet ./server`, `gofmt` clean.
- `go build ./server ./cmd/artex`, `go vet ./server`, `gofmt` clean on the rebased branch.
- `go test ./... -count=1` against PostgreSQL 16.2 with `scram-sha-256` and `ARTEX_PG_DSN`: all packages green (run on the original base 1418228). After rebasing onto a706a9a, `go test ./server` ran again: everything passes except the timing-sensitive `TestClaimHeartbeatRenewsThenCancelsOnTakeover` and `TestClaimLostEndsGateWait`, which also fail intermittently on upstream main without this branch (4 of 6 runs).
- New: `server/internal_err_test.go` (generic body, log carries method + path, nil request tolerated) and `server/login_throttle_test.go` (per-account delay, no lockout, hashed key).
- Updated: `server/webui_headers_test.go` (new CSP), `server/notify_settings_test.go` (expects the generic 500 body and checks that the store error does not leak).

## Notes

- `safeFSErr` is unchanged on purpose: it already maps filesystem errors to safe messages.
- `evidenceError` is unchanged: its 422 branch is a deliberate input contract.
- No HMAC added to the runner protocol; see `informe-auditoria-artex.md` section 9.6 for the reasoning (mTLS is the better option if the runner network ever gets more peers).
