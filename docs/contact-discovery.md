# Contact discovery preview

Run in a **fresh disposable PostgreSQL database** with an authenticated workspace user. The commands below assume the database has already been selected. Use the same database and preview clock for the web process and worker.

```sh
.venv/bin/python manage.py migrate
.venv/bin/python manage.py contacts_demo --count 100
.venv/bin/python manage.py runworker --contacts --loop
```

The demo refuses a populated company database. It seeds four offers, company evidence and database-backed simulated people with independent synthetic team-page observations. It processes one cycle and checks for zero enrollments, tasks and outbound writes. Newly screened reserved companies use the same queue. When the simulator has no matching people, the company remains visible for research. Real companies are excluded from preview processing. No provider keys are needed.

In **Operations → Contact discovery**, inspect the queue, simulated credit ledger, backfill preview, editable strategy versions and buyer performance. Open a row to see the preferred person, applicable contact, hierarchy, evidence, alternatives and history. In Main CRM filter by discovery state or roster count. One eligible buyer can be ready even if the remaining roster is incomplete. Discovery never grants release to the outreach scheduler.

## Decision rules

- Free Fit Check starts with Finance, Operations and company leadership. Select the relevant department for the affected software. Explicit procurement or operational ownership can elevate a departmental buyer.
- Prebuilt starts with the workflow owner. Monday.com prioritizes Operations and PMO. Client delivery evidence can elevate delivery leadership.
- Drupal uses organization and website purpose, including membership, publishing, fundraising and public services. An Executive Director can qualify.
- Rescue uses publisher structure and reported symptoms. Never turn a reported failure into an unsupported explanation of its cause.

The editable strategy uses ordered arrays of title groups. Separate equivalent titles with a vertical bar. Profiles select an organizational or software hierarchy. Context maps an affected function, site purpose or failure to roles. A strategy edit creates a new version. Refresh a company to reassess it. An existing active cadence retains its buyer.

Resolve the correct buyer organization and verify a current title independently. The simulator requires a dated current source, name, title, employer and supporting excerpt. Employment expires after 30 days. Confirmed centralized purchasing links to an independently qualified, unambiguous buying company with the same offer. The subsidiary never duplicates that roster. Conflicting, held or suppressed entities block the link. Unknown purchasing authority leaves the normal hierarchy in place. Select a primary and up to two complementary responsibilities. Deterministic ties use functional relevance, business unit, company size preferences, seniority and the stable person identifier. Email and phone availability affect the applicable contact only.

## Operations and recovery

Use the authenticated `/api/contacts/` workspace routes. Every write except backfill preview takes a fresh UUID in `key`. Replay the same key and input if an acknowledgement is lost. Company discovery and refresh accept `workflow` set to `email_first`, `call_first` or `call_only`. Telephone-first settings assess channel readiness only. The existing outbound scheduler remains email-first.

Each simulated lookup reserves its possible cost under the workspace budget lock. Identity and email share one budget, and telephone has its own. A mobile lookup reserves up to nine credits. Existing numbers are reused. Workload targets never affect these decisions. Pending telephone receipts are checked on subsequent cycles. An uncertain dispatch retains its reservation. Reconcile the simulated provider response as `confirmed` or `not_charged` before retrying. Never replay a provider request with an unknown outcome.

To add simulated inventory use `SimulatedPerson` records with identifiers starting with `sim-`, the exact reserved employer domain and a current independent evidence object. See the demo command for the fixture format. Test numbers use the reserved +1 202 555 01xx range.

## Production dependencies

The preview worker cannot call external providers. The separate disabled transport covers [Apollo People Search](https://docs.apollo.io/reference/people-api-search), [saved contacts](https://docs.apollo.io/reference/search-for-contacts), [bulk enrichment](https://docs.apollo.io/reference/bulk-people-enrichment) and [result polling](https://docs.apollo.io/reference/poll-webhook-result). A separately authorized pilot still requires provider account validation, production employment evidence collection, live receipt reconciliation, budget configuration and operator checks of ten companies before expansion to fifty. No live credentials, enrollment or messaging are part of this preview.
