# Security review log — Field Service Operations

## Review — 26 December 2026: viewer and technician mutation boundaries

**Finding:** The initial route review found checklist updates and work-order blocking required authentication and checked technician assignment but did not first restrict the allowed roles. A VIEWER account could therefore reach these mutation paths if it supplied an existing work-order ID.

**Impact:** Broken Function Level Authorization (BFLA / OWASP API5). This was an application authorization flaw, not an authentication or database bypass.

**Remediation:** Added explicit allowlists for ADMIN, DISPATCHER and TECHNICIAN on both endpoints. Retained the object-level check that a technician may mutate only a work order assigned to their technician account.

**Regression evidence:** Tests cover viewer denial for checklist updates and blocking, and denial for a different technician attempting checklist/block changes on another technician's work order.

## Review — 27 December 2026: directory object-scope review

**Finding:** Authenticated technicians could enumerate the full customer directory, including email addresses unrelated to assigned work. All authenticated roles could enumerate the technician directory, exposing staff contact details and skills beyond the dispatch roles that need them.

**Change:** Technician customer results are limited to customers with work orders assigned to that technician. The technician directory is available to administrators and dispatchers; a technician can retrieve only their own profile; viewers are denied directory access.

**Regression evidence:** Added customer object-scope, technician self-only directory and viewer denial tests. These are included in the full local workflow suite.

## Review — 27 December 2026: unlinked technician identity and workflow concurrency

**Finding:** Technician assignment checks directly compared work_order.technician_id with user.technician_id. For a technician user without a linked profile, both values could be NULL, causing an unassigned work order to be treated as assigned. The same null-equality issue affected customer/work-order listings and start, checklist, parts, block and completion routes.

**Impact:** Broken Object Level Authorization (BOLA / OWASP API1). This could disclose unassigned customer/work-order information and permit state changes from an orphan technician account.

**Remediation:** Added one shared assignment guard that rejects technician identities without a linked technician profile and rejects any work order not assigned to the profile. Applied it to object detail and every technician execution endpoint; list endpoints reject orphan technician identities instead of filtering for NULL.

**Additional correctness fixes:** Work-order row locks serialize start, checklist, parts-use, block, resume, completion and cancellation transitions on PostgreSQL. Added an explicit resume action for blocked work. Removed the one-part-per-work-order uniqueness restriction so repeated part consumption is represented as distinct usage records. Added a PostgreSQL race test for concurrent part consumption.

**Regression evidence:** Local SQLite suite: 21 passed; two PostgreSQL-only concurrency tests skipped. Python compilation, browser JavaScript syntax and a fresh SQLite Alembic migration passed. Hosted PostgreSQL race behaviour, Docker build and security scanner results require successful hosted runs.

This is source review plus automated regression testing. It is not an independent penetration test, third-party audit or OWASP ASVS compliance assessment.
