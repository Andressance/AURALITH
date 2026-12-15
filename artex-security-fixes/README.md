# ARTEX security fixes

Security fixes from the ARTEX audit (`../informe-auditoria-artex.md`), exported
as patches against `BaaRai/ARTEX` at `a706a9a` (`main` on 2026-12-15).

Apply them on top of that commit:

```sh
git checkout -b security/audit-hardening a706a9a
git am artex-security-fixes/0001-*.patch artex-security-fixes/0002-*.patch \
       artex-security-fixes/0003-*.patch artex-security-fixes/0004-*.patch
```

What each patch contains:

1. `0001` - CSP for the console and API, per-account login delay, generic 500
   replies with method and path in the server log, 0600/0700 archive blobs,
   https or loopback only in the capture extension, PATCH in CORS, no default
   database password, `toolchain go1.26.12`, new tests.
2. `0002` - `CONTRIBUTING.md` and `docs/go-test-isolation.md`: the Go suite
   needs `ARTEX_PG_DSN` and a PostgreSQL with `scram-sha-256`.
3. `0003` - the 23 `http.StatusInternalServerError` sites that still echoed the
   raw error.
4. `0004` - the last 5 raw 500s (findings, intents, intercept).

Verified with `go build ./server ./cmd/artex`, `go vet ./server` and
`go test ./server` against PostgreSQL 16.2 with `scram-sha-256`.
