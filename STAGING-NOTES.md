# Staging notes (work branch) — Memnar #1118 / #1119

Treat **https://tanco.tangentcode.com/** as staging while on branch `work`.
Nobody else is using it for this verification window.

## What was broken (2026-09-18)

1. **tanco.service crash-loop (203/EXEC)**  
   Venv at `/home/michal/ver/tanco/.venv` pointed at `/bin/python3.11`, which had been removed from the host (deadsnakes packages purged). Process had kept running on a deleted inode until restart, then failed permanently. Site returned 502; `POST /auth/pre` had previously returned 500 under the dying process.

2. **Empty challenge DB**  
   `~/.tanco.sdb` had 0 challenges / 0 tests, so `/c.json` was `[]` and `tanco init` could not select `learntris-classic`.

3. **Import path not a drop-in restore**  
   `tanco migrate` + `tanco import` on `/home/michal/ver/learntris/testplan.org` failed (incomplete migrate; invalid test name `nudge.<`). Used known-good backup DB instead.

## What we changed on staging (ops, not live "production" intent)

- Created git branch `work` from `main` (`a447580`).
- Rebuilt `.venv` with **Python 3.12.3** and `pip install -e .`.
- Old broken venv renamed to `.venv-py311-broken-YYYYMMDD`.
- Restored DB: copied `~/.tanco-as-server.sdb` → `~/.tanco.sdb` (45 tests, `learntris-classic`). Empty DB backed up as `~/.tanco.sdb.empty-backup-*`.
- `sudo systemctl restart tanco.service` — active, `/` 200, `POST /auth/pre` 200, `/c.json` lists learntris-classic.

## Suggested durable follow-ups (code / ops)

- Pin or document runtime Python (3.12+) in README / unit file; avoid hard dependency on a removed 3.11 binary.
- Consider committing a bootstrap/seed path for `learntris-classic` (or fix migrate/import for `nudge.<` and full v0.1→v0.2).
- Client `tanco login` opens browser silently and blocks on `auth/jwt` with no printed URL — setup page should note the URL pattern `/auth/login?pre=...` for headless environments.
- Setup page command list is stale vs tanco 0.4.0 (missing: bind, migrate, run, send, share, spawn, status, version; wording diffs on check/next/show/test).

## Not changed

- No nginx / cert changes.
- No Firebase / Google OAuth client changes.
- Did not push `work` to origin unless explicitly requested after review.
