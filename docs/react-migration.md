# React and DRF migration

This migration replaces the operator presentation layer. The approved screening rules, PostgreSQL records, timing, worker, outbox, simulator and Django admin are the baseline. The preview remains local and simulated.

| Current route or interaction | React route | DRF replacement |
|---|---|---|
| Today calls, LinkedIn, replies, held, completed, pagination, summary fragment | `/?show=…&page=…` | `GET /api/today/` with the same filters and summary |
| Inline task evidence and local due time | Today row and company evidence link | `GET /api/today/` and `GET /api/work/{id}/` |
| Start, outcome selection, Amsterdam follow-up date and row refresh | Today row | `POST /api/work/{id}/start/` and `POST /api/work/{id}/outcome/` with the existing action key |
| Company intake, evidence search, sorting and pagination | `/crm/main/?intake=1&q=…&sort=-date_added&page=…` | `GET /api/crm/prospects/` |
| Opening offer, readiness, roster, screening history, source evidence and outreach history | `/companies/{id}/#screening` | `GET /api/companies/{id}/` |
| Feed coverage, experiment totals, uncertain writes, pending compensation | `/operations/` | `GET /api/operations/` |
| Sign in, safe next URL and sign out | `/login/?next=…` and masthead sign-out | `GET/POST/DELETE /api/session/` with Django sessions and CSRF |
| Django support admin | `/admin/` | Existing Django admin |

1. Capture the pre-migration baseline and implement session handling and the Today read/action API. Verify eligible start, outcome replay, stale conflict, permissions and CSRF against PostgreSQL.
2. Run the full Today flow in React, including evidence, result and updated queue counts. Reuse the current canvas, blue accent, slate text, system typography and left-aligned work table. Keep evidence and action together in each row.
3. Migrate Pipeline, Company and Operations with the same URLs and filters. Check loading, empty, error and stale states.
4. Remove the operator templates, fragment handlers and vendored HTMX once the React surfaces pass parity checks. Keep admin. Verify the clean-clone start, Django tests, type check, production build and browser flow.

## Runtime and intentional differences

Django serves the compiled React shell at the operator URLs and assets under `/static/ui/`. In development, the Vite proxy preserves the browser Host so Django can enforce same-origin CSRF checks. Session bootstrap issues a CSRF token. Login rotates it, and React keeps it in memory. All operational API reads and writes require an authenticated Django session.

JavaScript is required for the operator workspace. Django's support admin retains its own login, permissions and templates. The former HTML work POSTs, summary fragment and logout form endpoint were replaced by JSON actions. Validation errors have JSON messages. A stale action returns HTTP 409 with the current row and summary. The UI shows the reason and does not retry the old action automatically. Filter state stays in the URL, and pending requests, empty results and failures are identified in the screen.

All task transitions use the original eligibility and outcome services. React sends the existing action key, and the backend owns idempotency, audit events, updated counts and outbox writes. No change was made to the qualification, assignment, re-screening, outreach, worker or simulator services.
