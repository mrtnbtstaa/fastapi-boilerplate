# Security Checklist - FixFlow Backend API

Use this checklist for every release and production deployment.

## Pre-Release Security Checks

### Authentication
- [ ] JWT `SECRET_KEY` is ≥32 chars, random, not default
- [ ] `JWT_ALGORITHM` is HS256/HS384/HS512 (not `none`)
- [ ] `JWT_ISSUER` and `JWT_AUDIENCE` configured
- [ ] Access token expiry ≤ 30 minutes
- [ ] Refresh token expiry ≤ 7 days
- [ ] Refresh token rotation enabled
- [ ] Token blacklisting works (logout, rotation)
- [ ] Password reset invalidates refresh tokens
- [ ] Password strength enforcement active
- [ ] No account enumeration in auth endpoints
- [ ] OTP max attempts configured (≤ 5)
- [ ] OTP expiry ≤ 10 minutes

### Authorization
- [ ] RBAC roles/permissions seeded
- [ ] `require_permission` used on all protected endpoints
- [ ] Resource ownership validation on user endpoints
- [ ] Superuser bypass documented
- [ ] No unauthorized access to other users' data

### API Security
- [ ] `TrustedHostMiddleware` configured with actual domains
- [ ] `SecurityHeadersMiddleware` active
- [ ] `Content-Security-Policy` for HTML responses
- [ ] `Strict-Transport-Security` in production
- [ ] `X-Frame-Options: DENY`
- [ ] `X-Content-Type-Options: nosniff`
- [ ] `Referrer-Policy` set
- [ ] `Permissions-Policy` restrictive
- [ ] CORS origins specific (no `*` with credentials)
- [ ] Request body size limit configured (1MB default)
- [ ] Rate limiting enabled (general + auth-specific)
- [ ] Idempotency keys supported for mutations

### Configuration
- [ ] `DEBUG=false` in production
- [ ] `SECRET_KEY` not in version control
- [ ] `.env` in `.gitignore`
- [ ] Production validation passes on startup
- [ ] `BCRYPT_ROUNDS` appropriate for hardware
- [ ] `TRUSTED_HOSTS` no wildcards
- [ ] `CORS_ORIGINS` no wildcards with credentials

### Database
- [ ] PostgreSQL with TLS
- [ ] Connection pooling configured
- [ ] No raw SQL execution
- [ ] Soft deletes for user data
- [ ] Unique constraints on email
- [ ] Passwords never logged

### Redis
- [ ] Redis with TLS/auth
- [ ] Separate DBs for cache/sessions/rate-limit
- [ ] TTLs on all keys
- [ ] Fail-open behavior documented

### Logging & Monitoring
- [ ] Structured JSON logging
- [ ] Request ID correlation
- [ ] Audit logging for security events
- [ ] No sensitive data in logs
- [ ] Error responses don't leak stack traces
- [ ] SQLAlchemy echo disabled
- [ ] Log aggregation configured

### Dependencies
- [ ] `pip-audit` passes (no known CVEs)
- [ ] `bandit` SAST passes (no high/critical)
- [ ] `detect-secrets` clean (no real secrets)
- [ ] Lockfile committed (`uv.lock`)
- [ ] Dev dependencies separated

### Infrastructure
- [ ] Dockerfile uses non-root user
- [ ] Health checks configured
- [ ] Reverse proxy with TLS
- [ ] Database not publicly exposed
- [ ] Redis not publicly exposed
- [ ] Resource limits set
- [ ] Secrets via secure mechanism

---

## Production Deployment Checklist

### Pre-Deploy
- [ ] Run full test suite: `uv run pytest`
- [ ] Run security scans: `uv run bandit -r src/`, `uv run pip-audit`, `uv run detect-secrets scan`
- [ ] Verify `.env.production` has all required values
- [ ] Database migrations tested: `uv run alembic upgrade head`
- [ ] Seed roles: `uv run backend-api-admin seed-roles`
- [ ] Create superuser: `uv run backend-api-admin create-superuser ...`

### Deploy
- [ ] Deploy with zero-downtime strategy
- [ ] Verify health endpoints: `/health`, `/health/ready`
- [ ] Verify auth endpoints work
- [ ] Verify rate limiting works
- [ ] Verify audit logs being written
- [ ] Verify security headers present
- [ ] Verify trusted host validation works
- [ ] Verify CORS works for frontend

### Post-Deploy
- [ ] Monitor error rates
- [ ] Monitor auth failure rates
- [ ] Monitor rate limit hits
- [ ] Verify log aggregation working
- [ ] Run smoke tests against production
- [ ] Update deployment documentation

---

## Incident Response Checklist

### Suspected Breach
- [ ] Isolate affected systems
- [ ] Preserve logs (audit, application, access)
- [ ] Rotate `SECRET_KEY` immediately
- [ ] Invalidate all sessions (flush Redis)
- [ ] Force password reset for affected users
- [ ] Review audit logs for scope
- [ ] Notify stakeholders per policy

### Rate Limit / DoS
- [ ] Check Redis availability
- [ ] Adjust rate limits if needed
- [ ] Block offending IPs at firewall
- [ ] Enable stricter auth rate limits
- [ ] Monitor for distributed attacks

### Compromised Credentials
- [ ] Force password reset for user
- [ ] Invalidate all user tokens (increment pwd_version)
- [ ] Review user's audit log
- [ ] Check for unauthorized role changes
- [ ] Notify user

### Vulnerability Disclosure
- [ ] Acknowledge within 24 hours
- [ ] Assess impact within 72 hours
- [ ] Develop fix/patch
- [ ] Coordinate disclosure timeline
- [ ] Release patch
- [ ] Publish advisory

---

## Quarterly Security Review

- [ ] Run `pip-audit` and update dependencies
- [ ] Review and rotate `SECRET_KEY`
- [ ] Review audit logs for anomalies
- [ ] Penetration test (annual minimum)
- [ ] Review RBAC roles/permissions
- [ ] Update threat model
- [ ] Review and update this checklist
- [ ] Security training for team
- [ ] Verify backup/restore procedures
- [ ] Test incident response plan

---

## Configuration Reference

### Required Environment Variables
```env
SECRET_KEY=                    # ≥32 random chars
DATABASE_URL=                  # postgresql+asyncpg://...
REDIS_URL=                     # redis://...
```

### Security-Critical Variables
```env
DEBUG=false                    # Must be false in production
JWT_ALGORITHM=HS256           # HS256|HS384|HS512
JWT_ISSUER=fixflow            # Your issuer identifier
JWT_AUDIENCE=fixflow-api      # Your API identifier
BCRYPT_ROUNDS=12              # 12-14 recommended
TRUSTED_HOSTS=api.example.com # Actual domains only
CORS_ORIGINS=https://app.example.com
MAX_REQUEST_BODY_SIZE=1048576 # 1MB
```

### Rate Limiting
```env
RATE_LIMIT_ENABLED=true
RATE_LIMIT_LIMIT=100
RATE_LIMIT_WINDOW=60

AUTH_RATE_LIMIT_ENABLED=true
AUTH_RATE_LIMIT_LIMIT=10
AUTH_RATE_LIMIT_WINDOW=300
AUTH_RATE_LIMIT_LOCKOUT_WINDOW=900
```

### OTP
```env
OTP_EXPIRE_MINUTES=5
OTP_LENGTH=6
OTP_MAX_ATTEMPTS=5
```

### Email (Required for OTP/Password Reset)
```env
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=noreply@example.com
SMTP_PASSWORD=                # Required for sending
SMTP_FROM=noreply@example.com
SMTP_START_TLS=true
```

---

## Security Contacts

| Role | Contact |
|------|---------|
| Security Team | security@example.com |
| On-Call | +1-XXX-XXX-XXXX |
| Vulnerability Disclosure | GitHub Security Advisory |

---

*Last Updated: 2026-12-09*
*Version: 1.0*