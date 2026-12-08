# Security Documentation - FixFlow Backend API

This document describes the security architecture, controls, and configuration for the FixFlow Backend API.

## Table of Contents

1. [Authentication & Authorization Design](#authentication--authorization-design)
2. [Token Lifecycle](#token-lifecycle)
3. [Password Security](#password-security)
4. [API Security Controls](#api-security-controls)
5. [Rate-Limiting Strategy](#rate-limiting-strategy)
6. [CORS and Trusted Hosts](#cors-and-trusted-hosts)
7. [Security Headers](#security-headers)
8. [Secrets Management](#secrets-management)
9. [Database Security](#database-security)
10. [Logging and Audit Trails](#logging-and-audit-trails)
11. [File Upload Security](#file-upload-security)
12. [Deployment Security](#deployment-security)
13. [Security Configuration Instructions](#security-configuration-instructions)

---

## Authentication & Authorization Design

### Authentication Flow

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Client    │────▶│  /auth/     │────▶│  Redis      │
│             │     │  login      │     │  (rate      │
└─────────────┘     └──────┬──────┘     │  limit)     │
                           │            └─────────────┘
                           ▼
                    ┌─────────────┐
                    │  Validate   │
                    │  Credentials│
                    └──────┬──────┘
                           │
              ┌────────────┴────────────┐
              ▼                         ▼
       ┌─────────────┐           ┌─────────────┐
       │   Success   │           │   Failure   │
       │  ┌───────┐  │           │  Log audit  │
       │  │Access │  │           │  Return 401 │
       │  │Token  │  │           └─────────────┘
       │  │Refresh│  │
       │  │Token  │  │
       │  └───────┘  │
       └─────────────┘
```

### Authorization Model

**Role-Based Access Control (RBAC)**
- Roles: `admin` (wildcard `*`), `viewer` (`users:read`)
- Users assigned roles via `user_roles` table
- Permissions stored in `role_permissions` table
- Superusers bypass all permission checks

**Resource Ownership**
- Users can access their own resources (`/users/me`, `/users/{own_id}`)
- Users with `users:read` can access any user
- Superusers have unrestricted access

### Permission Checks

```python
# Require specific permission
@router.get("/users", dependencies=[Depends(require_permission("users:read"))])

# Require ownership OR permission
@router.get("/users/{user_id}", dependencies=[Depends(check_user_access)])
```

---

## Token Lifecycle

### Access Tokens
- **Algorithm**: HS256 (configurable: HS256/HS384/HS512)
- **Expiration**: 30 minutes (configurable: `ACCESS_TOKEN_EXPIRE_MINUTES`)
- **Claims**: `sub`, `type`, `iat`, `nbf`, `exp`, `iss`, `aud`, `jti`, `email`, `pwd_version`
- **Storage**: Client-side only (never stored server-side)
- **Revocation**: Blacklisted in Redis on logout (TTL = remaining token life)

### Refresh Tokens
- **Algorithm**: Same as access token
- **Expiration**: 7 days (configurable: `REFRESH_TOKEN_EXPIRE_DAYS`)
- **Claims**: `sub`, `type`, `iat`, `nbf`, `exp`, `iss`, `aud`, `jti`, `pwd_version`
- **Rotation**: Each use generates new pair; old token blacklisted
- **Revocation**: Blacklisted on rotation, logout, or password change
- **Password Change Invalidation**: Embedded `pwd_version` claim compared to Redis

### Token Flow

```
Login ──▶ Access Token (30m) + Refresh Token (7d)
                │                    │
                │  Use for API       │  Store securely
                │  requests          │  (HttpOnly cookie
                │                    │   or secure storage)
                ▼                    ▼
         ┌─────────┐           ┌─────────────┐
         │ Expired │           │ Valid       │
         └────┬────┘           └──────┬──────┘
              │                       │
              ▼                       ▼
       POST /auth/refresh     POST /auth/refresh
              │                       │
              ▼                       ▼
       New Access +        New Access + New Refresh
       New Refresh         (old refresh blacklisted)
```

### Token Blacklisting
- Stored in Redis with key: `bl:{sha256(token)}`
- TTL = token's remaining lifetime
- Checked on every authenticated request
- Fail-open: Redis unavailable allows request (logged)

---

## Password Security

### Hashing
- **Algorithm**: bcrypt with SHA-256 pre-hashing
- **Rounds**: 12 (configurable: `BCRYPT_ROUNDS`)
- **Pre-hash**: SHA-256 to handle passwords > 72 bytes
- **Verification**: Constant-time comparison via `bcrypt.checkpw`

### Strength Requirements
- Minimum 8 characters, maximum 128
- At least one: uppercase, lowercase, digit, special character
- Not in common password list (1000+ entries)
- No sequential characters (abc, 123, qwerty, etc.)

### Password Reset
- Single-use tokens (32-char URL-safe)
- 15-minute expiration
- No account enumeration (always returns success)
- Invalidates all refresh tokens on completion

### OTP (One-Time Passwords)
- 6 digits (configurable: `OTP_LENGTH`)
- 5-minute expiration (configurable: `OTP_EXPIRE_MINUTES`)
- Max 5 attempts (configurable: `OTP_MAX_ATTEMPTS`)
- Purposes: `login`, `verify_email`, `reset_password`
- Delivered via email (SMTP)

---

## API Security Controls

### Request Validation
- All inputs validated via Pydantic models
- Unknown filter/sort fields ignored (not errors)
- Email normalization (lowercase, trim)
- File upload: Not implemented

### Response Security
- Standardized envelope: `{success, message, data, meta, errors}`
- No sensitive data in responses (passwords, tokens)
- Consistent error format (no stack traces in production)
- Cache-Control: no-store for auth endpoints

### HTTP Methods
- Auth endpoints: POST only
- User endpoints: GET, PATCH, DELETE (with permissions)
- Idempotency: POST/PATCH/PUT/DELETE support `Idempotency-Key`

---

## Rate-Limiting Strategy

### General Rate Limiting (`RateLimitMiddleware`)
- Sliding window (Lua script for atomicity)
- Per IP + path
- Default: 100 requests / 60 seconds
- Headers: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Window`
- Fail-open on Redis failure

### Auth-Specific Rate Limiting (`AuthRateLimitMiddleware`)
- Stricter limits for authentication endpoints
- Default: 10 requests / 5 minutes
- Progressive lockout: 15 minutes after limit exceeded
- Tracks by IP + email (for login/register) or IP only
- Endpoints protected:
  - `/auth/login`
  - `/auth/login-json`
  - `/auth/register`
  - `/auth/forgot-password`
  - `/auth/reset-password`
  - `/auth/send-otp`
  - `/auth/verify-otp`

### Configuration
```env
RATE_LIMIT_ENABLED=true
RATE_LIMIT_LIMIT=100
RATE_LIMIT_WINDOW=60

AUTH_RATE_LIMIT_ENABLED=true
AUTH_RATE_LIMIT_LIMIT=10
AUTH_RATE_LIMIT_WINDOW=300
AUTH_RATE_LIMIT_LOCKOUT_WINDOW=900
```

---

## CORS and Trusted Hosts

### CORS (`CORSMiddleware`)
- Configurable origins (default: `http://localhost:3000`)
- Credentials allowed only for specific origins (not `*`)
- All methods/headers allowed (can be restricted)
- Exposes `X-Request-ID` header

### Trusted Hosts (`TrustedHostMiddleware`)
- Validates `Host` header against allowed list
- Default: `localhost`, `127.0.0.1`, `testserver`
- Production: Must configure actual domains
- Rejects requests with invalid Host header (400)

### Configuration
```env
CORS_ORIGINS=["https://app.example.com", "https://admin.example.com"]
TRUSTED_HOSTS=app.example.com,admin.example.com,api.example.com
```

---

## Security Headers

Applied via `SecurityHeadersMiddleware` to all responses:

| Header | Value | Purpose |
|--------|-------|---------|
| `X-Content-Type-Options` | `nosniff` | Prevent MIME sniffing |
| `X-Frame-Options` | `DENY` | Prevent clickjacking |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | Control referrer info |
| `Permissions-Policy` | `accelerometer=(), camera=(), ...` | Restrict browser features |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains; preload` | Enforce HTTPS (prod only) |
| `Content-Security-Policy` | `default-src 'none'; frame-ancestors 'none';` | Restrict resources (HTML only) |
| `Cache-Control` | `no-store, no-cache, must-revalidate, private` | No caching for auth endpoints |

---

## Secrets Management

### Environment Variables
All secrets stored in `.env` (git-ignored):

```env
# Required
SECRET_KEY=                    # ≥32 chars, random, for JWT signing
DATABASE_URL=                  # postgresql+asyncpg://user:pass@host/db
REDIS_URL=                     # redis://host:port/db

# Optional (with defaults)
JWT_ALGORITHM=HS256           # HS256, HS384, or HS512
JWT_ISSUER=fixflow            # Token issuer claim
JWT_AUDIENCE=fixflow-api      # Token audience claim
BCRYPT_ROUNDS=12              # Password hashing cost
SMTP_PASSWORD=                # SMTP auth password
```

### Production Requirements
- `SECRET_KEY`: ≥32 chars, not default, rotated periodically
- `DEBUG=false`: Enables production validations
- `DATABASE_URL`: PostgreSQL with TLS
- `REDIS_URL`: Redis with TLS/auth
- `TRUSTED_HOSTS`: Actual domains (no wildcards)
- `CORS_ORIGINS`: Specific origins (no wildcards with credentials)

### Validation
Startup fails in production (`DEBUG=false`) if:
- `SECRET_KEY` is weak or default
- `CORS_ORIGINS` contains `*`
- `TRUSTED_HOSTS` contains `*`

---

## Database Security

### ORM Usage
- All queries via SQLAlchemy 2.0 async ORM
- No raw SQL execution
- Parameterized queries prevent injection

### Connection Security
- Connection pooling: `DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=20`
- Pool pre-ping enabled
- SQLite: WAL mode, foreign keys, busy timeout

### Data Protection
- Soft deletes (`deleted_at` column)
- Passwords: bcrypt hashed (never stored in plaintext)
- Tokens: Never stored (only blacklist hashes)
- Emails: Lowercase, unique index

### Multi-Tenancy
- Not implemented (single-tenant)
- Row-level security would require additional implementation

---

## Logging and Audit Trails

### Structured Logging
- JSON output via `structlog`
- Request ID correlation via `RequestContextMiddleware`
- Log levels: DEBUG, INFO, WARNING, ERROR
- Noise reduction: uvicorn.access, sqlalchemy.engine, aiosmtplib at WARNING

### Audit Logging (`AuditService`)
Events logged (to Redis + structured logger):

| Event Type | When |
|------------|------|
| `login.success` | Successful authentication |
| `login.failure` | Failed authentication |
| `logout` | Explicit logout |
| `token.refresh` | Token rotation |
| `password.change` | Password reset completion |
| `password.reset.request` | Reset email sent |
| `password.reset.complete` | Password changed |
| `email.verification` | Email verified via OTP |
| `otp.sent` | OTP email sent |
| `otp.verified` | OTP validated |
| `otp.failed` | OTP validation failed |
| `user.register` | New user registered |
| `user.update` | User profile updated |
| `user.delete` | User soft-deleted |
| `user.role.change` | Role assignment changed |
| `permission.denied` | Authorization failure |
| `rate_limit.exceeded` | Rate limit hit |

### Log Format (JSON)
```json
{
  "timestamp": "2026-12-08T16:30:00.123456Z",
  "level": "info",
  "logger": "backend_api.services.auth_service",
  "request_id": "abc123",
  "method": "POST",
  "path": "/api/v1/auth/login",
  "audit_event": {
    "event_type": "login.success",
    "user_id": 42,
    "email": "user@example.com",
    "ip_address": "192.168.1.1",
    "success": true,
    "details": {}
  }
}
```

---

## File Upload Security

**Not Currently Implemented**

If file uploads are added in the future, implement:
- MIME type validation (not just extension)
- File signature (magic bytes) verification
- Maximum file size limits
- Filename sanitization (prevent path traversal)
- Virus/malware scanning integration
- Secure storage (non-public, signed URLs)
- Content-Type enforcement on download

---

## Deployment Security

### Container (Recommended)
- Use non-root user
- Read-only root filesystem
- Drop all capabilities
- Health checks: `/health` (liveness), `/health/ready` (readiness)
- Resource limits (CPU, memory)
- Secrets via Docker secrets or env vars (not images)

### Network
- Database: Private network, no public exposure
- Redis: Private network, auth enabled, TLS
- API: Behind reverse proxy (nginx/Traefik)
- TLS termination at proxy
- HSTS enabled via proxy headers

### Monitoring
- Alert on: High error rates, rate limit hits, auth failures
- Audit log aggregation (ELK, Splunk, etc.)
- Dependency vulnerability scanning in CI/CD

---

## Security Configuration Instructions

### Quick Start (Development)
```bash
cp .env.example .env
# Edit .env with your values
uv run alembic upgrade head
uv run backend-api-admin seed-roles
uv run backend-api-admin create-superuser admin@example.com --role admin
uv run backend-api
```

### Production Checklist
- [ ] `DEBUG=false`
- [ ] Strong `SECRET_KEY` (≥32 random chars)
- [ ] `DATABASE_URL` with PostgreSQL + TLS
- [ ] `REDIS_URL` with Redis + TLS/auth
- [ ] `TRUSTED_HOSTS` = your domains
- [ ] `CORS_ORIGINS` = your frontend domains
- [ ] `SMTP_*` configured for emails
- [ ] `BCRYPT_ROUNDS=12+` (higher = slower but more secure)
- [ ] Reverse proxy with TLS termination
- [ ] Monitoring/alerting configured

### Key Rotation
```bash
# 1. Generate new secret
openssl rand -base64 48

# 2. Add to .env as NEW_SECRET_KEY
# 3. Deploy with both OLD and NEW (support both)
# 4. After all tokens expired, remove OLD
```

### Increasing Bcrypt Rounds
```bash
# 1. Increase BCRYPT_ROUNDS in .env
# 2. On next login, re-hash with new rounds
# 3. Update user record
```

### Rate Limit Tuning
```env
# Higher traffic apps
RATE_LIMIT_LIMIT=1000
RATE_LIMIT_WINDOW=60

# Stricter auth
AUTH_RATE_LIMIT_LIMIT=5
AUTH_RATE_LIMIT_WINDOW=300
AUTH_RATE_LIMIT_LOCKOUT_WINDOW=1800
```

---

## Security Contacts

- Report vulnerabilities: security@example.com
- Security issues: Create private GitHub security advisory
- Responsible disclosure: 90-day coordination period