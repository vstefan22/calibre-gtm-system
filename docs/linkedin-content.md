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

## ChatGPT subscription setup

The local preview supports [Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source) for an eligible account. It uses the official direct OAuth flow and the account-specific model catalog. Keep provider storage owner-only and outside version control. The default local storage is `.chatgpt-editorial/`. Set `CALIBRE_CHATGPT_STORAGE` to an isolated private directory for a separate installation. The local OAuth origin defaults to `http://127.0.0.1:8000`. Set `CALIBRE_CHATGPT_ORIGIN` to the exact loopback origin if you change ports.

1. Open [LinkedIn Content](http://127.0.0.1:8000/linkedin/) and expand **ChatGPT subscription**. Select **Continue with ChatGPT** and authorize plan usage for the intended account.
2. Open [ChatGPT Usage](https://chatgpt.com/settings/usage). On a personal plan, turn off app credit use and keep this app’s weekly limit below 100%, such as 25%. A Business workspace administrator must verify that the member has included usage and cannot use workspace credits. Calibre GTM requires your confirmation because the public OAuth API does not expose those credit settings. [OpenAI’s account usage guide](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)
3. Confirm the settings in Calibre GTM and select **Enable subscription usage**. The account model catalog determines the available models. The editorial worker uses the real Amsterdam calendar for connected runs. If the upcoming week already contains a released fixture batch, use **Find a week by its Monday** under **Cutoff and future topics** to select an unused week, or wait for the following one.

Start the web app and the dedicated editorial worker in separate terminals. The standard worker continues to handle the outreach simulator and the fixture editor.

```sh
./.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend run build
./.venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload
./.venv/bin/python manage.py runworker --editorial --loop
```

| Stage | Default | Reasoning effort |
| --- | --- | --- |
| Public web research and topic planning | GPT-6.2 Sol | Medium |
| Voice-matched draft | GPT-6.1 Terra | Low |
| Independent fact and editorial review | GPT-6.2 Sol | Medium |

If Terra is unavailable, the writer can use GPT-6.2 Sol or GPT-6.1 Sol at low effort. Research and validation can use GPT-6.1 Sol at medium effort. Each alternative must be listed for the signed-in account. Operator overrides are available through `CALIBRE_LINKEDIN_RESEARCH_MODEL`, `CALIBRE_LINKEDIN_WRITER_MODEL` and `CALIBRE_LINKEDIN_REVIEW_MODEL`. A configured model must also be listed for the account. Astra is opt-in. The model defaults are based on the [OpenAI model catalog](https://developers.openai.com/api/docs/models), including Terra’s natural writing specialization. Review actual voice fidelity on the first batch.

The worker makes a single public research request for the batch, without founder materials, and saves its citations. Those citations are topic research. For publication evidence, attach an approved excerpt with provenance through Materials. Writer and checker requests use bounded context, successful stages are saved, and a quota error stops the run until you retry. Completed batches remain stable. An OAuth token is the only OpenAI credential used by this provider.

### Verification with the connected account

The local tests exercise signed token verification, model routing, stage contracts, quota handling and retry through mocked OpenAI responses. Live authorization, JSON response mode, web search entitlement, and the account’s usage accounting still need verification on the intended account. For the first batch, use synthetic editorial inputs with one supported claim and one unsupported claim. Check the citation history, verify the unsupported claim stays out of the ready queue, inspect the writing style and confirm Calibre GTM usage in ChatGPT Settings. The local preview does not publish to LinkedIn.
