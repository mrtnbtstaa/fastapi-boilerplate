# FixFlow Backend API

A production-minded FastAPI boilerplate: async SQLAlchemy 2, JWT auth with refresh
rotation, Redis-backed rate limiting, DB-backed idempotency, RBAC, structured
logging, and a full pytest suite.

## Stack

| Concern | Choice |
| --- | --- |
| Runtime | Python 3.13, uv |
| Web | FastAPI + Starlette |
| Database | PostgreSQL (asyncpg), SQLAlchemy 2 async, Alembic |
| Cache / limits | Redis |
| Auth | PyJWT (HS256), bcrypt password hashing, OAuth2 password flow |
| Logging | structlog → JSON on stdlib logging |
| Tests | pytest + pytest-asyncio + httpx + SQLite (aiosqlite) |

## Quick start

```bash
# 1. Install dependencies (including dev tools)
uv sync --all-groups

# 2. Configure
cp .env.example .env
#    - set DATABASE_URL / REDIS_URL
#    - set a strong SECRET_KEY (>= 32 chars) once DEBUG=false

# 3. Create the schema
uv run alembic upgrade head

# 4. Optional: seed roles and an admin user
uv run backend-api-admin seed-roles
uv run backend-api-admin create-superuser admin@example.com --role admin

# 5. Run
uv run backend-api          # reads HOST/PORT from settings
# or
uv run uvicorn backend_api.main:app --reload
```

API docs: <http://localhost:8000/docs> · health: `/health` · readiness: `/health/ready`

> **Security:** `.env` is git-ignored. The repository previously contained a live
> database password in `.env` and `alembic.ini`; rotate that password and keep the
> new value only in your local `.env`.

## API surface

| Method | Path | Auth | Notes |
| --- | --- | --- | --- |
| GET | `/` | – | service metadata |
| GET | `/health` | – | liveness |
| GET | `/health/ready` | – | DB + Redis readiness (503 when degraded) |
| POST | `/api/v1/auth/register` | – | creates user, sends verification OTP |
| POST | `/api/v1/auth/login` | – | OAuth2 form (`username` = email) |
| POST | `/api/v1/auth/login-json` | – | JSON login |
| POST | `/api/v1/auth/refresh` | – | rotates the refresh token |
| POST | `/api/v1/auth/logout` | bearer | revokes access + optional refresh token |
| POST | `/api/v1/auth/forgot-password` | – | no account enumeration |
| POST | `/api/v1/auth/reset-password` | – | single-use token |
| POST | `/api/v1/auth/send-otp` | – | `purpose`: login / verify_email / reset_password |
| POST | `/api/v1/auth/verify-otp` | – | verifies OTP and marks email verified |
| GET | `/api/v1/auth/me` | bearer | current user |
| GET | `/api/v1/users` | `users:read` | offset or cursor pagination, search, filters |
| GET | `/api/v1/users/me` | bearer | current user |
| GET | `/api/v1/users/{id}` | `users:read` | |
| PATCH | `/api/v1/users/{id}` | `users:update` | |
| DELETE | `/api/v1/users/{id}` | `users:delete` | soft delete |

All responses use one envelope:

```json
{
  "success": true,
  "message": "OK",
  "data": {},
  "meta": null,
  "errors": null
}
```

### Pagination

- `GET /api/v1/users?mode=offset&page=1&size=20&sort_by=email&order=asc`
- `GET /api/v1/users?mode=cursor&size=20&order=desc` → pass `meta.next_cursor` back
  as `cursor`.

### Idempotency

Send `Idempotency-Key: <opaque value>` on `POST/PATCH/PUT/DELETE`. The first 2xx
response is stored for `IDEMPOTENCY_TTL_HOURS`; retries with the same caller,
path and body replay it. Reusing a key with a different payload returns `422`.
Keys are scoped to the caller so users cannot collide with each other.

### RBAC

Permissions are attached to roles (`RolePermission`) and users to roles
(`user_roles`). `require_permission("...")` accepts `"*"` as a wildcard, and
superusers bypass checks. Example: `backend-api-admin seed-roles` creates
`admin` (`*`) and `viewer` (`users:read`).

## Project layout

```
src/backend_api/
├── api/            # routers (v1)
├── core/           # config, database, redis, security, logging, deps
├── exceptions/     # AppException hierarchy + handlers
├── middleware/     # request id, rate limit, idempotency
├── models/         # SQLAlchemy models
├── repositories/   # generic async repository + user repository
├── schemas/        # Pydantic request/response models
├── services/       # auth, users, email
├── utils/          # response envelope, pagination, retry
├── cli.py          # backend-api-admin
└── main.py         # app factory
```

## Testing

```bash
uv run pytest                      # 51 tests
uv run pytest --cov=backend_api    # coverage
uv run ruff check src tests alembic
uv run ruff format --check src tests alembic
```

Tests are hermetic: they use a temporary SQLite database, an in-memory cache
double, and disable the rate limiter. No Postgres or Redis is required.

## Configuration

Every setting is documented in `.env.example`. Notable ones:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DEBUG` | `false` | verbose errors + SQL echo |
| `SECRET_KEY` | – | JWT signing; validated in non-debug |
| `DATABASE_URL` | – | `postgresql+asyncpg://...` |
| `REDIS_URL` | `redis://localhost:6379/0` | cache, OTP, sessions, rate limit |
| `BCRYPT_ROUNDS` | `12` | password hashing cost |
| `RATE_LIMIT_ENABLED` | `true` | Redis sliding-window limiter |
| `IDEMPOTENCY_ENABLED` | `true` | idempotency middleware |
| `CORS_ORIGINS` | `["http://localhost:3000"]` | JSON array or comma-separated |

When `DEBUG=false`, startup fails if `SECRET_KEY` is weak or CORS is `*`.

## Migrations

```bash
uv run alembic revision --autogenerate -m "add x"
uv run alembic upgrade head
uv run alembic downgrade -1
```

`alembic/env.py` reads `DATABASE_URL` from application settings; `alembic.ini`
contains no credentials.

## Design notes

- **Single import root:** all modules import `backend_api.*` (never `src.backend_api.*`),
  so models/settings are only instantiated once.
- **Async repositories:** filtering, search, sorting and joins are validated;
  unknown filter/sort fields are ignored or fall back instead of raising 500s.
- **Soft delete:** `UserRepository` hides `deleted_at` rows from reads.
- **Token revocation:** logout and refresh rotation blacklist token hashes in Redis
  with the token's remaining TTL (raw tokens are never stored).
- **Fail-open middleware:** an unavailable Redis degrades rate limiting and
  revocation checks but does not take the API down; readiness reports it.
