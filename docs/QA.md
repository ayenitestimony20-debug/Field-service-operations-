# Quality and verification record

## Checks run locally

| Check | Result | Scope |
|---|---|---|
| Pytest workflow suite | PASS — 21 passed | Login, invalid tokens, RBAC, technician object scope including orphan accounts, customer-directory scoping, technician-directory privacy, skill matching, schedule overlap, stale versions, checklist gates, repeated parts usage, audit events, timezone validation, cancellation/resumption and viewer-denial regressions |
| PostgreSQL race tests | SKIPPED LOCALLY — 2 | Competing dispatch requests and concurrent parts consumption require PostgreSQL; SQLite does not implement the production row-lock semantics |
| Alembic migration | PASS | Fresh SQLite database created from the checked-in migration |
| Browser JavaScript syntax | PASS | node --check web/app.js |
| Python compilation | PASS | python -m compileall -q app tests migrations |
| CI workflow YAML | PARSED | Hosted execution is the authoritative result |

## Regression review — 27 December 2026

The review added access-control tests after identifying directory disclosure and a null-identity edge case: a technician account without a linked technician profile could match unassigned work because both IDs were NULL. A shared assignment guard now denies that account across customer/work-order reads and all technician work-order actions.

Parts usage now supports multiple records for the same part/work-order, and blocked work can be explicitly resumed with an audit event. Lifecycle and inventory mutations take work-order/part row locks on PostgreSQL.

## Configured CI checks

The GitHub workflow provisions PostgreSQL 18, installs pinned Python dependencies, applies the migration, enables the PostgreSQL-only concurrency tests, runs the SQLite workflow/authorization suite, compiles Python, checks browser JavaScript and builds the Docker image.

A separate security workflow configures CodeQL for Python and JavaScript/TypeScript, pip-audit and Gitleaks. A workflow definition is not a passing scan: hosted runs must complete and findings must be reviewed.

## Not yet verified

- Successful hosted PostgreSQL migration and both concurrency race tests.
- Docker image build and Compose startup.
- Browser interaction, responsive layout and accessibility audit.
- CodeQL, dependency and secret-scan results.
- External deployment, load testing and independent penetration testing.

SQLite tests do not prove PostgreSQL row-locking correctness. The dedicated race tests must pass in hosted CI before those controls are described as verified.
