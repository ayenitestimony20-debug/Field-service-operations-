# Field Service Operations

A field-service management platform for customer assets, service work orders, technician dispatch, SLA visibility, checklists, parts usage and customer completion sign-off.

## What is implemented

- FastAPI REST API with OpenAPI documentation and a same-origin browser console.
- Argon2id password hashing and short-lived signed JWT access tokens.
- Explicit role authorization for administrators, dispatchers, technicians and read-only users.
- Customer, asset and technician records.
- Required-skill matching recommendations and a dispatch-time required-skill gate.
- Conflict-aware dispatch with technician-row locking in PostgreSQL, overlap detection and optimistic work-order version checks.
- Work-order lifecycle: requested → scheduled → in progress ↔ blocked → completed, with explicit resume and audited cancellation.
- Required checklist enforcement before completion.
- Transactional parts stock deduction with row locking and distinct usage records for repeated part consumption.
- Customer sign-off name, completion timestamp and notes.
- Audit events for operational mutations.

## Stack

Python 3.13+, FastAPI, SQLAlchemy 2, Pydantic 2, PostgreSQL, SQLite for fast local workflow tests, PyJWT, Argon2id, pytest, vanilla JavaScript, Docker and GitHub Actions.

## Local run

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Set a unique `JWT_SECRET` (at least 40 characters) and database URL. Example for SQLite:

```powershell
$env:JWT_SECRET = "replace-with-a-random-secret-at-least-40-characters"
$env:DATABASE_URL = "sqlite:///./field_service.db"
alembic upgrade head
python -m app.bootstrap_admin --email admin@example.com --password "A-unique-password-of-14-chars"
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` for the console and `/docs` for OpenAPI. The FastAPI app serves the static console from the same origin.

## Security controls and limitations

- Public self-registration is absent. Create the first administrator using the CLI bootstrap command; provision other accounts through a trusted operator process.
- Technician accounts without a linked technician profile are explicitly denied. Technicians can read customer records only when those customers have work assigned to them, and can view only their own technician profile.
- Administrators and dispatchers manage the technician directory. Viewers cannot enumerate staff profiles.
- Work-order actions enforce technician assignment; row locks serialize mutable workflow state, and optimistic versions reject stale completion/dispatch writes.
- PostgreSQL dispatch locks a technician row before checking schedule overlap. Parts use locks both the work order and part row before stock deduction.
- JWT secrets must be injected through the deployment environment. Never commit .env files or production credentials.
- The browser stores the short-lived bearer token in `sessionStorage` for this portfolio implementation. A production deployment should replace this with a reviewed HttpOnly, Secure, SameSite session design and CSRF protections as appropriate.
- Rate limiting, MFA, password reset, technician invitations, notifications, backups, operational observability, load tests and independent penetration testing are not included.
- Customer sign-off records the confirming customer's name and timestamp; it is not a legally verified electronic signature.
- Parts quantity updates use a row lock, but a dedicated append-only parts stock ledger and immutable movement policy are still needed before treating stock records as financially auditable.

## Verification

Verification evidence recorded 27 December 2026:

- **21 local SQLite workflow and authorization tests pass.**
- **Hosted PostgreSQL 18 CI passed** on the dependency-update branch for `email-validator==2.4.0`: fresh migration, Python compilation, the workflow/authorization suite, both PostgreSQL concurrency tests, dashboard JavaScript syntax and Docker image build all completed successfully. [CI run](https://github.com/ayenitestimony20-debug/Field-service-operations-/actions/runs/52081510178)
- **Main-branch security workflow passed** CodeQL for Python and JavaScript/TypeScript, `pip-audit` and Gitleaks on the patched dependency set. [Security run](https://github.com/ayenitestimony20-debug/Field-service-operations-/actions/runs/52081260323)
- The main-branch CI run on the same dependency-update commit failed at GitHub runner setup before any project command executed; the complete hosted CI pass above covers the newer `email-validator` dependency branch.
- Fresh SQLite migration, Python compilation and browser JavaScript syntax checks also pass locally.

SQLite tests do not prove PostgreSQL locking correctness; the separate PostgreSQL race tests are the evidence for the two concurrency paths. No production API deployment, load test or independent penetration test is claimed.

## Project documentation

- `docs/ARCHITECTURE.md` — application layers, data boundaries and transaction design.
- `docs/THREAT_MODEL.md` — STRIDE threats and mitigations.
- `docs/SECURITY_VERIFICATION.md` — controls, tests and release gates.
- `docs/SECURITY_REVIEW_LOG.md` — findings, remediation and regression evidence.
- `docs/QA.md` — local and hosted verification record.

A source repository is not proof of professional employment. This project is presented as portfolio engineering work, with local, hosted and deployment evidence kept distinct.
