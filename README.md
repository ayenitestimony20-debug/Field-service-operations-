# Field Service Operations

A field-service workflow platform covering customer assets, work orders, technician dispatch, checklists, parts usage, SLA reporting and customer sign-off.

## Engineering scope

- FastAPI REST API with SQLAlchemy and Alembic migrations.
- Argon2id password hashing and short-lived signed JWT access tokens.
- Role-based authorization for administrators, dispatchers, technicians and read-only users.
- Technician/customer object scoping, skill matching, dispatch conflict checks and optimistic version validation.
- PostgreSQL row-locking for technician dispatch and inventory parts usage.
- Audit events for operational state changes.
- Browser operations console with plain JavaScript.

## Verification status

The current local source package has **18 passing SQLite workflow/authorization tests**. One PostgreSQL-only concurrent-dispatch test is deliberately skipped locally; it must pass in hosted PostgreSQL CI before the database-concurrency claim is considered verified. Python compilation, the fresh SQLite migration and dashboard JavaScript syntax checks passed locally.

Docker build, hosted CI, dependency audit, CodeQL, Gitleaks and public API deployment have not yet been verified. This is not a claim of penetration testing or production readiness.

## Security correction

Technicians are now limited to customers with work orders assigned to them. Administrators and dispatchers can access the technician directory; technicians can see only their own profile; viewers are denied directory enumeration. Regression tests cover these access-control rules.

## Stack

Python 3.13, FastAPI, SQLAlchemy, PostgreSQL, Alembic, PyJWT, Argon2id, pytest, JavaScript, Docker and GitHub Actions.

## Local verification

```bash
python -m pytest -q
python -m compileall -q app migrations tests
node --check web/app.js
```

The PostgreSQL concurrency test requires `RUN_POSTGRES_TESTS=1` and a disposable PostgreSQL database. Do not run it against production data.
