# Architecture

```text
Browser console (vanilla JS)
          |
          | same-origin HTTPS / JSON
          v
FastAPI routes + Pydantic validation
          |
          +-- JWT authentication + role/assignment checks
          +-- work-order lifecycle and dispatch rules
          +-- checklist and parts-use workflows
          +-- audit event writer
          |
          v
SQLAlchemy 2 / PostgreSQL
          +-- customers, assets, technicians, users
          +-- work orders, schedule, checklist
          +-- parts, usage, audit events
          +-- Alembic versioned schema migrations
```

The API owns business rules; the browser is a thin client. Optimistic version values reject stale dispatch and completion commands. PostgreSQL row locks serialize dispatch decisions that target the same technician and work-order mutations that update lifecycle state or consume parts.

A future release should add a PostgreSQL range exclusion constraint for schedule intervals, making overlapping active assignments impossible even if a new code path bypasses the service-level check.

The API does not publicly expose account registration. Administrators are bootstrapped from a trusted shell and additional users are provisioned by an operator. This keeps account creation separate from customer-facing service-request flows.

## Current design boundaries

- Single-organization deployment; no multi-tenant isolation claim.
- PostgreSQL is the target production database. SQLite is used for fast workflow tests only.
- The browser console is served by FastAPI from the same origin.
- Database migrations are versioned through Alembic.
- Dispatch and parts-use race tests exercise PostgreSQL behaviour in hosted CI.
