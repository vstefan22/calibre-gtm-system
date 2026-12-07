# Code quality pass

Baseline on the completed migration: 19 PostgreSQL tests, type check and production build passed. There was no frontend lint script.

## Trace and priorities

Today submits the server's action key to the DRF work action. The service locks the company and item, checks the current state and records the outcome and completion intent in one transaction. The worker claims the intent, dispatches through the simulator outside the claim transaction and reconciles the result. The API remains authoritative for eligibility and side effects.

- `gtm/workspace.py` accepted a changed follow-up date on a replay and could recognize an unrelated task's key. Bind all replay checks to the saved item and compare the stored follow-up date.
- `frontend/src/Today.tsx` assigned whole-queue counts from row responses in arrival order. It also kept request locks in each mounted row. Refresh canonical queue data after mutations, handle rejected and uncertain results, and keep locks in one client store across route changes.
- `gtm/api.py` and `gtm/serializers.py` performed eligibility lookups for each row on Today and Pipeline. Load read-side evidence, rosters, holds, suppressions and feed coverage in batches, preserving the same rule functions and locked write checks.
- `frontend/src/api.ts` mixed transport and state. Move API data to TanStack Query, keep URL filters and local drafts in place, and use one Material UI theme and component set for operator controls.

## Where code belongs

| Concern | Location |
|---|---|
| Operator routes, Material UI palette, typography and defaults | `frontend/src/app/` |
| HTTP, CSRF, expired-session handling and shared table or feedback controls | `frontend/src/shared/` |
| Screens, typed contracts, query keys, and API operations | `frontend/src/features/{today,pipeline,company,operations,session}/` |
| Per-item submission locks and operator notices across route changes | `frontend/src/features/today/workUi.ts` |
| Django HTTP parsing, permissions and serialization | `gtm/api.py` and `gtm/serializers.py` |
| Batched read projections | `gtm/workspace_queries.py` |
| Eligibility, locked transitions, outbox reconciliation and external simulation | `gtm/eligibility.py`, `gtm/workspace.py`, `gtm/transitions.py`, `gtm/worker.py`, and `gtm/simulator.py` |

React Query owns authenticated API data. Zustand contains only request locks and feedback, URL parameters own filters, and drafts stay in the form. After a work action, refresh the queue and the affected company and outbox views. Rejected actions show the API reason. Lost responses are uncertain and are never automatically retried. The backend still protects against replays across tabs, clients, and process restarts.

Batched read-side checks reuse the eligibility rules. Today and Pipeline used the same number of SQL queries for one and eight rows in PostgreSQL regression tests. Start still takes the existing locks and checks current data. No schema or API shape changes were needed.

## Deferred

Operations lists all unresolved actions, and Company includes its full screening history. Paginating them would change the existing response and operator navigation, so this pass kept those contracts. Revisit with representative larger datasets. Worker scheduling still scans companies and unresolved actions each cycle. Changing those scan boundaries needs load measurements and separate coverage for due jobs, leases, and late reconciliation. No provider abstraction was added around the sole simulator adapter.
