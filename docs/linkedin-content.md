# LinkedIn Content implementation

## Repository mapping

The commercial specification supplied by the operator governs editorial behavior. The workspace uses the existing React shell, Material UI, TanStack Query, Django sessions and CSRF, PostgreSQL, and the Django worker loop. The editor uses local component state. An editorial run uses database-backed stage receipts in that worker. The repository has an Apollo simulator but no AI/search adapter, durable generic job model, or configured private upload storage. The module uses a typed fixture provider and Django private file storage for preview.

The work surface uses the existing ink, blue, paper, cool gray, and status palette with system typography. A single seven-row schedule anchors the page, with the selected draft in a separate reading panel and research details below the copy. The layout stacks at narrower widths.

## Phases

1. Read the commercial specification and repository instructions, map the runtime, and run baseline checks.
2. Build author-scoped records, transactional services, stage receipts, fixture providers and the weekly scheduler.
3. Build the week, draft review, voice and materials screens.
4. Verify PostgreSQL, the UI build, and the fixture preview. Record the acceptance results below.

## Verification

Baseline passed before implementation with 52 PostgreSQL tests, 3 frontend tests, lint, type checking and the production build. No pre-existing failures appeared.

The clean PostgreSQL 17 migration applied `linkedin.0001_initial`. Two consecutive demo runs produced the seven distinct dates of 14–20 December 2026 with one batch and seven selected revisions. The fixture deliberately withholds an unsupported commercial claim and fills its slot with a cleared replacement. The remaining cleared reserve and a stored image are available in the interface.

| Acceptance item | Proof |
| --- | --- |
| Complete Saturday batch | `test_saturday_cutoff_amsterdam_and_automatic_worker` covers the weekday stage boundary, Amsterdam midnight and DST, saved cutoff, seven dates and replay. A clean database demo confirmed 7/7 twice. |
| Three-stage workflow | `test_checker_cites_underlying_material_and_replaces_blocked_draft` checks the stage receipts, exact claim locator, the actual source and a rejected draft with a cleared replacement. |
| Defensible copy and assets | The unavailable-source, borrowed-personal-facts, exhausted-backup and uploaded-asset tests cover permission, authorship, missing or mismatched files and partial release. |
| Review and handoff | The approval/scheduling test and authenticated loopback smoke exercise review, approval, copy eligibility, manual scheduling, revision changes, a date-sensitive move, schedule update tracking and the prior confirmation. The HTTP check also downloads the private image. |
| Stability and concurrency | The cutoff replay and recovery tests cover deduplication, a timed-out stage, compare-and-set protection and stable released slots. PostgreSQL uniqueness and row locks enforce the write boundaries. |
| Voice and improvement | The voice isolation and next-run tests verify approved examples, explicit topic direction and a new voice version on the correct author. Stefan still needs to judge whether representative drafts sound like him. |
| Permissions and failure recovery | Authenticated API tests exercise CSRF, a different author, a private download and recoverable timeouts. The fixture provider performs no external calls. |
| Browser review | The browser access host was unavailable and the native Safari continuation expired. The authenticated loopback smoke passed. Manual visual checks remain open for the laptop layout, keyboard focus and actual clipboard interaction. |

Final verification passed with 62 PostgreSQL tests, 3 frontend tests, lint, type checking and the production build.

```sh
./.venv/bin/python manage.py check
./.venv/bin/python manage.py makemigrations --check --dry-run
./.venv/bin/python manage.py test gtm.linkedin.tests
./.venv/bin/python manage.py test
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
```

## Start and demo

Use the PostgreSQL setup in the README. Then run the following from the repository root.

```sh
./.venv/bin/python manage.py migrate
npm --prefix frontend run build
./.venv/bin/python manage.py linkedin_demo --username preview
./.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Open [LinkedIn Content](http://127.0.0.1:8000/linkedin/). In a second terminal, run `./.venv/bin/python manage.py runworker --loop` for newly queued work. The demo command also accepts `--monday YYYY-MM-DD` and prints sign-in credentials when it creates a fixture user. Keep the fixture clock for a reproducible week. Run the server and worker with `CALIBRE_PREVIEW_TIME=""` to exercise the scheduler against the system clock. Private files default to `.private-media/`; set `CALIBRE_PRIVATE_MEDIA` to use a separate directory for an isolated database.

## Live provider verification

The repository has no usable live AI or research provider. `CALIBRE_LINKEDIN_PROVIDER=fixture` selects the offline implementation. Public material can be pasted with its URL and provenance. A URL without captured evidence stays unverified. A LinkedIn profile reference also stays unverified in preview, and an alternate voice needs approved samples.

Before introducing a live adapter, verify the approved provider's current official structured response, research and usage contracts. With separately authorized credentials and synthetic inputs, prove that each stage validates its schema, reads the intended author-scoped material and returns traceable evidence. Check unavailable URLs, source retrieval dates, incompatible assets, out-of-budget responses, timeouts and retry safety. Validate usage accounting against a controlled provider response, and keep network calls outside the database lock before enabling the adapter. Use a held-out source and intentionally false assertion to verify the checker independently of the writer. Have Stefan review default and alternate draft samples before treating output as ready for his real publication workflow. Scheduling remains a human action in LinkedIn.
