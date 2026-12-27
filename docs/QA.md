# Quality and verification record

## Checks run locally

| Check | Result | Scope |
|---|---|---|
| Pytest workflow suite | PASS — 21 passed | Login, invalid tokens, RBAC, technician object scope including orphan accounts, customer-directory scoping, technician-directory privacy, skill matching, schedule overlap, stale versions, checklist gates, repeated parts usage, audit events, timezone validation, cancellation/resumption and viewer-denial regressions |
| PostgreSQL race tests | PASS — 2 hosted | Competing dispatch requests cannot double-book one technician; concurrent parts consumption cannot reduce stock below zero |
| Alembic migration | PASS | Fresh SQLite database created from the checked-in migration; hosted PostgreSQL migration also passed |
| Browser JavaScript syntax | PASS | `node --check web/app.js` |
| Python compilation | PASS | `python -m compileall -q app tests migrations` |
| Docker build | PASS — hosted | Docker image build completed in the successful hosted CI run |

## Hosted evidence — 27 December 2026

- Full PostgreSQL 18 CI run: [GitHub Actions run 52081510178](https://github.com/ayenitestimony20-debug/Field-service-operations-/actions/runs/52081510178). This successful run used the dependency-update branch with `email-validator==2.4.0` and completed migration, compilation, the full workflow/authorization suite, both PostgreSQL concurrency tests, JavaScript syntax validation and Docker build.
- Security scan: [GitHub Actions run 52081260323](https://github.com/ayenitestimony20-debug/Field-service-operations-/actions/runs/52081260323). CodeQL for both languages, pip-audit and Gitleaks passed on the patched main-branch dependency set.
- The later main-branch CI attempt failed during GitHub runner setup before any project command executed. It is an infrastructure startup failure, not a failed application test. The full hosted CI pass above is on the dependency-update branch, not represented as a main-branch CI pass.

## Regression review — 27 December 2026

The review added access-control tests after identifying directory disclosure and a null-identity edge case: a technician account without a linked technician profile could match unassigned work because both IDs were `NULL`. A shared assignment guard now denies that account across customer/work-order reads and all technician work-order actions.

Parts usage now supports multiple records for the same part/work-order, and blocked work can be explicitly resumed with an audit event. Lifecycle and inventory mutations take work-order/part row locks on PostgreSQL.

## Not yet verified

- External deployment of the API and persistent database.
- Browser interaction, responsive layout and accessibility audit across target browsers.
- Authenticated DAST, load testing and independent penetration testing.
- A dedicated parts inventory ledger, immutable audit retention and production operational alerting.

SQLite tests do not prove PostgreSQL row-locking correctness. The hosted PostgreSQL race tests are the relevant evidence for the two tested concurrency paths.
