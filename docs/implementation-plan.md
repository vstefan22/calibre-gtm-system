# First Calibre GTM preview

The technical plan and outreach playbook govern this release. The preview runs on synthetic data and a database-backed Apollo simulator.

| Order | Milestone | Dependencies | Acceptance check |
|---|---|---|---|
| 1 | Bootstrap Django 5.2 and PostgreSQL. Add identity, evidence, screening, routing, roster, suppression, event and outbox schema. | Local Python and PostgreSQL. | `python manage.py migrate` and `python manage.py check`. |
| 2 | Import the repeatable fixture batch, append versioned screening, and allocate complete SaaS pairs. | Schema and synthetic evidence. | `python manage.py test gtm.tests.IntakeTests`. |
| 3 | Schedule due work, ingest message revisions, reconcile durable external actions, and run handoff and re-entry. | Assigned offers, fully verified synthetic rosters and simulator. | `python manage.py test gtm.tests.WorkerTests`. |
| 4 | Build Today, evidence and screening views, Start and outcome capture. | Worker transitions and local operator session. | `python manage.py test gtm.tests.WorkspaceTests` and local HTTP smoke check. |
| 5 | Verify the repeatable demo and record the Apollo tenant validation gate. | Prior preview checks. Live validation requires authorized controlled recipients and tenant inputs. | Run the README setup and `python manage.py test`. Confirm Today and company evidence render and record the result in implementation progress. |

The approved rollout remains integration proof, foundation, first lane, Drupal and buyer intent, Rescue discovery, then re-engagement and live ramp. This release exercises local slices of several milestones. Tenant integration proof, measured sourcing pilots, Sheets mirroring, and live launch remain separate gates.
