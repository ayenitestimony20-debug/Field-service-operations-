# Threat model — Field Service Operations

## Scope and assumptions

A single-organization field-service application. Administrators create users through trusted operator commands. Dispatchers create and assign work; technicians see only assigned work orders; viewers have read-only access to selected operational data. The browser console calls a same-origin FastAPI service backed by PostgreSQL.

## Assets

- Customer contact details, asset locations and service history.
- User credentials, JWT signing secret and active access tokens.
- Technician schedules and assigned work orders.
- Parts stock, usage records and completion/sign-off records.
- Audit events used to investigate operational changes.

## Trust boundaries

1. Browser to API: bearer token and user-controlled request payloads cross an untrusted client boundary.
2. API to database: ORM queries and state transitions enforce role, assignment and data-integrity rules.
3. Operator shell to database: bootstrap/provision commands are trusted administrative entry points.
4. Deployment environment to API: JWT secret, database URL and CORS origins are injected configuration.

## STRIDE-oriented threats and controls

| Threat | Example | Current control | Residual risk / next test |
|---|---|---|---|
| Spoofing | Stolen or forged bearer token | JWT signature, issuer and expiry validation; inactive user lookup | No MFA, token revocation list or refresh rotation |
| Tampering | Client changes work-order IDs, status or stock quantities | Role and technician-assignment checks; expected version; database constraints | Add PostgreSQL concurrent update tests and fuzz input schemas |
| Repudiation | User disputes a dispatch or completion action | Actor-attributed audit events and timestamps | Audit retention, tamper resistance and operator access need hardening |
| Information disclosure | Technician reads another technician's order or unrelated customer | Assignment guard, technician-scoped customer list and self-only staff profile | Broaden negative tests and run authenticated DAST |
| Denial of service | Password guessing or expensive repeated requests | No application-level rate limiter currently | Add shared rate limiting, request limits and monitoring |
| Elevation of privilege | Viewer attempts a work-order mutation | Explicit role allowlists plus technician assignment checks | Route-by-route review and automated negative authorization cases |

## Security test cases

- Unauthenticated requests to protected endpoints return 401.
- Invalid JWTs are rejected.
- Viewers cannot create records, mutate work, enumerate technicians or read audit events.
- A technician without a linked technician profile is denied customer/work-order access and work-order actions.
- A technician cannot read or mutate a work order assigned to another technician.
- A dispatcher cannot assign a technician who lacks required skills or has an overlapping assignment.
- Stale work-order versions are rejected.
- Required checklist items must be complete before sign-off.
- Part stock cannot be reduced below zero, including under concurrent consumption.

The automated suite covers representative cases. It is not an exhaustive security assessment or penetration test.
