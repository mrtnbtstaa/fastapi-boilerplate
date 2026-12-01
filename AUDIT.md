# Code audit — FixFlow backend API

Date: 2026-12-01 · Scope: entire `apps/backend_api` package.
Baseline: the application **did not import** (see C1) and had no tests.

## Critical (app could not run / security broken)

| # | Issue | Fix |
| --- | --- | --- |
| C1 | `from jose import JWTError` imported the PyPI package `jose` (a Python-2 script), causing `SyntaxError` at import. | Removed `jose`/`jwt` packages; standardized on PyJWT 2.15 (`jwt.InvalidTokenError`). |
| C2 | Mixed import roots (`src.backend_api.*` vs `backend_api.*`) loaded the same modules twice, creating two `Settings`, two `Base` registries and duplicate model classes. | Every module now imports `backend_api.*`. |
| C3 | Auth routes called the service with the wrong shapes: `login(email=..., password=...)` vs `login(data: LoginRequest)`, `refresh(str)` vs `RefreshRequest`, `forgot_password(str)` vs `EmailRequest`, `send_otp(str)` vs `EmailRequest`. Every login/refresh/register path raised `TypeError`. | Service signatures changed to primitive arguments and callers updated. |
| C4 | `passlib` had no bcrypt backend installed → `MissingBackendError` on every password hash; bcrypt also silently truncates at 72 bytes. | Replaced passlib with direct `bcrypt`, SHA-256 pre-hashing so long passwords keep full entropy. |
| C5 | The live database password was committed in `.env` and `alembic.ini`. | `.env` is git-ignored; `.env.example` added; `alembic.ini` no longer contains credentials. **Rotate the exposed password.** |
| C6 | Missing declared dependencies (`pydantic-settings`, `email-validator`, `python-multipart`, `bcrypt`) meant a clean install failed at runtime. | Added to `pyproject.toml`; resolved with `uv sync`. |

## High

| # | Issue | Fix |
| --- | --- | --- |
| H1 | Logout blacklisted tokens, but `get_current_user` never checked the blacklist; refresh tokens were neither checked nor rotated. Logout was cosmetic. | Access and refresh tokens are checked against Redis; refresh rotates and revokes the presented token. Raw tokens are never stored (SHA-256 keys). |
| H2 | Any authenticated user could list, inspect and modify every user. | `users:read`, `users:update`, `users:delete` permissions via `require_permission`; superuser and `"*"` wildcard bypass. |
| H3 | `UserRead.permissions` read `self.__dict__["_permissions"]` — a key that never exists, so it was always `[]`. | Computed from `roles`; `RoleRead` now exposes flattened permissions. |
| H4 | Offset pagination with the `roles` outer join counted duplicate rows and could page duplicate users. `sort_by`/dotted filters were resolved without validation, causing 500s. | `DISTINCT` entity selection, distinct count, validated sort/filter fields with a safe fallback. |
| H5 | Cursor pagination had no tiebreaker (skip/duplicate rows) and could not deserialize datetimes. | Added `id` tiebreaker, typed cursor coercion, explicit `ValueError` on malformed cursors, primary-key cursor for users. |
| H6 | Soft delete existed on the model but no read path filtered `deleted_at`. | Repository filters soft-deleted rows in get/list/cursor; `DELETE /users/{id}` added. |
| H7 | Idempotency middleware used `BaseHTTPMiddleware` + a second DB connection, which deadlocked SQLite, and keys were global — one user could replay another user's response. Also unbounded growth and no race handling. | Rewritten as pure ASGI middleware so the request transaction commits first; keys scoped by caller; 2xx replay; conflict detection; TTL cleanup; `IntegrityError` race handling. |
| H8 | Rate limiter crashed every request with 500 when Redis was unavailable. | Fails open with a warning; OPTIONS/health/docs skipped. |
| H9 | Validation handler passed `RequestValidationError.errors()` (containing non-serializable `ctx` objects) straight to JSON. | Sanitized + `jsonable_encoder`; stable error envelope. |
| H10 | OTP codes could be brute-forced and never marked the user verified. | Attempt counter (`OTP_MAX_ATTEMPTS`), constant-time compare, single-use, `verify_email` marks the user verified. |

## Medium

- CORS `allow_origins=["*"]` combined with `allow_credentials=True` is rejected by browsers → credentials are disabled when wildcard is used; wildcard forbidden in non-debug.
- Missing `__init__.py` files in most subpackages → added for reliable packaging/imports.
- SQLite lacked WAL/foreign keys/busy timeout → configured for dev/tests; pool args made dialect-aware.
- `JWT_ALGORITHM`, weak production `SECRET_KEY`, and wildcard CORS are now validated at startup.
- Email sending: HTML-escaped values, 587 STARTTLS / 465 implicit TLS, 10s timeout, retry only on transient SMTP/OS errors.
- structlog now integrates with stdlib logging (JSON) and a request-id middleware binds `request_id`/method/path.
- Added `/health/ready` (DB + Redis), `/` metadata, conditional docs, engine disposal and Redis shutdown.
- Added `backend-api-admin` CLI (`seed-roles`, `create-superuser`).
- Password hashes are never serialized (`hashed_password` is not part of `UserRead`), and settings/secret values are not logged.
- `get_db` now commits on success and rolls back on failure.

## Tests added

51 tests, ~79% coverage, hermetic (temporary SQLite + in-memory cache double):

- health/root/request-id/404 envelope
- register/login/form login/refresh rotation/logout revocation
- password reset (single use, no enumeration), OTP verification + lockout
- idempotency replay, payload-conflict, caller scoping
- RBAC (401/403, role permissions, superuser), soft delete
- offset filters/search/pagination, cursor pagination, invalid cursor
- repository distinct counts with M2M joins, malformed cursor
- security (hashing, long passwords, token type/expiry/signature, blacklist keys)
- CLI role seeding and superuser creation

Run:

```bash
uv run pytest
uv run ruff check src tests alembic
```

## Remaining recommendations (not blocking)

1. Add a DB index on `idempotency_keys.created_at` (TTL cleanup) and consider Redis
   for idempotency at higher throughput.
2. Trust proxy headers (`X-Forwarded-For`) behind a load balancer for accurate
   per-client rate limits.
3. Token versioning or `password_changed_at` so password reset invalidates
   outstanding access/refresh tokens.
4. Detect refresh-token reuse families and alert/lock the account.
5. Add account lockout/backoff for repeated failed logins.
6. Remove or wire the unused placeholder schemas (`schemas/account.py`,
   `schemas/common.py`, `schemas/pagination.py`).
7. Add a CI workflow that runs ruff, pytest and `alembic upgrade head` against a
   disposable Postgres service.
8. Re-run the dependency scanner online (the existing `deps-report.md` was
   offline, so licenses/vulnerabilities were never checked).
