# Implementation progress

## 2026-12-29 · Four built-in offers

Retired Adobe Commerce from screening, simulated enrollment, CRM, reporting and Blog. Free Fit Check, Prebuilt and Drupal retain simulator mappings. Rescue remains unmapped. The sourcing target is 40 companies across four offers. The 50-call target does not cap due US work. Custom offers remain unrestricted.

Applied blog 0005, crm 0016, gtm 0006 and saas 0012 after backing up local PostgreSQL and pausing the two workspace workers. Both resumed after migration. The unused campaign was removed. On databases with linked history the migration keeps those links under a retired campaign and disables its scripts. Existing assignments and screening evidence remain intact. Blog keeps six launch articles under their original keys.

Fresh and upgraded databases both reported four built-ins. All 292 Django tests passed on a fresh PostgreSQL database, including linked campaign and Blog migration checks. The simulator replay passed three balanced pairs, 63 US calls, zero UK calls, late acceptance, reply cancellation and suppression on re-entry. Django checks, migration drift checks, Ruff, frontend lint, type checking, build and 27 frontend tests passed. Vite reported a large bundle. Authenticated HTTP checks covered the workspace routes and offer data, including company detail and Blog. No live outreach or deployment.

The browser host was unavailable. Next, visually verify the CRM offer list, screening filters, Operations, company detail, reporting and Blog destinations in the simulated preview when browser access returns. Restart long-running processes with simulation settings before using the updated worker code.

## Prebuilt Monday.com discovery

Prebuilt now posts the dotted `monday.com` technology value, 300–1,000 employee range, four locations including UK, dynamic list exclusions and pagination in the Company Search JSON body. GTM requests the company fields needed for screening and keeps 100 records per page. Archived `monday_com` searches remain eligible for local reuse. All 54 SaaS tests passed on PostgreSQL with simulated providers, including the intercepted HTTP payload and legacy queue checks. Next, restart the worker and inspect the first authorized Prebuilt search for returned count, headquarters and employee coverage. Live yield remains unverified.

## Free Fit Check Sales evidence

Removed the discovery validation switch after the operator tested the Apollo filters in their account. A mocked transport regression confirms the worker sends both filters with request tracking enabled. All 54 SaaS tests passed on PostgreSQL. The next step for an existing worker is to restart it with the updated code and start a new screening attempt.

The operator confirmed that a match from Apollo's 50+ Sales filter is sufficient when the response omits the exact count. GTM still holds contradictory results before paid verification. A migration returns companies held solely for this missing count to the queue when their archived Free Fit Check search used the filter. Prebuilt crossover checks still require evidence for Sales. All 54 SaaS tests passed on PostgreSQL with simulated providers. The next preview upgrade step is to apply migration 0008 alongside any earlier pending SaaS migrations.

## 2026-12-22 · SaaS acquisition and Operations

Implemented local-first per-offer inventory, discovery-time list exclusion, indexed PostgreSQL matching, durable filtered dual-technology attempts with membership for unmatched domains, batch CRM writes, managed-list sync with readback, versioned reconciliation and linked Operations history. See [screening setup and recovery](saas-intake.md). Completed evidence has no automatic expiry. The combined negative result cannot distinguish a missing company from absent signals. Legacy verification membership is unknown.

**Simulator benchmark** — 30 measured paired samples after warm-up on PostgreSQL with the original 25 companies per offer fixture, three misses, 20 qualifications per run and sync included. The original worker was loaded from the unchanged Git HEAD in memory for timing. Query and request baselines came from instrumentation of the original fixture. The new fixture counts SQL including transaction control and simulator queries. Timings exclude setup, waiting for the worker, UI refresh and live network latency.

| Scenario | Original → new median | Original → new p95 | Simulated calls | SQL statements |
|---|---|---|---|---|
| Fresh | 1307 → 246 ms (81.2% lower) | 2710 → 348 ms | 100 → 12 | 1949 → 249 |
| Saved | 1301 → 160 ms (87.7% lower) | 2461 → 262 ms | 85 → 7 | 1696 → 130 |

The screening summary went from 13 statements to 2 using scoped aggregates. The new run estimated 60 TheirStack credits in each scenario and two Apollo search credits only on the fresh run. These are simulated estimates. The 80% results apply to these scenarios, not every inventory size or provider contract. Scheduled drift checks, large managed lists, ambiguous responses and cold-start list creation can add calls. A sync read may span multiple real HTTP pages. No live tenant calls were made.

**Verification** — 178 Django tests passed on a fresh temporary PostgreSQL database. Frontend build, lint and six tests passed. Django detected no migration drift. Reproduce timing with `SAAS_SAMPLES=30 CALIBRE_SAAS_MODE=simulation .venv/bin/python manage.py test gtm.saas.test_performance --keepdb`.

**Next step** — apply migrations 0004–0007 to the backed-up preview database with the worker stopped, then restart both processes in simulation and check the Operations ledger in the browser. Independently authorized tenant contract testing remains a live rollout dependency. Validate filter enforcement, account identity matching, managed readback completeness and actual charges before considering activation. No outreach or deployment is part of this change.

## Preview complete

All five [implementation milestones](implementation-plan.md) are complete. The [README](../README.md) starts a fresh local PostgreSQL cluster, migrates it, loads the synthetic batch and boots Django on loopback. The app only instantiates the database-backed Apollo simulator.

| Milestone | Verification |
|---|---|
| Foundation | PostgreSQL 17 applied all migrations. Django reported zero system check issues and `makemigrations --check --dry-run` reported no pending migrations. |
| Intake and permanent routing | Three passing tests cover duplicate batches and aliases, immutable assignments, atomic 50/50 pairs with an odd remainder, and Drupal 7 pass, rejection, missing evidence and conflict. |
| Worker and recovery | Seven passing tests cover 63 US tasks with zero non-US tasks, message revisions, delayed task and enrollment acceptance after opt-out, two-business-day handoff, the three-person pilot rule, preserved suppression on re-entry and fresh executive re-entry under the original offer. |
| Today and audit views | Four passing tests cover evidence, full-text search, eligibility, stale reply coverage, authentication and CSRF, outcome replay, simulated task completion, and the Operations allocation display. |
| Fresh boot and HTTP preview | Seeded 71 synthetic companies. Replaying the demo preserved 63 ready calls. Authenticated localhost checks passed for the 50-call target, Start controls, held reply and its reason, the UK pipeline entry, Drupal screening and source evidence, the 1–1 SaaS allocation and the vendored HTMX asset. |

Final verification used Python 3.13, Django 5.2.20 and PostgreSQL 17. All 14 tests passed. The first HTTP smoke caught an enum iteration error in Operations. The correction passed the added regression test and a repeat of the HTTP smoke.

## Preview decisions

- The fixture supplies typed observations and explicitly resolved identities. Registered aliases resolve to the original company. The opening offer is immutable, including on re-import and re-entry. Other offer overlaps without a settled opening offer await review.
- Four illustrative offer mappings, verified roles and Apollo contact identifiers are synthetic. Rescue remains unmapped for enrollment. The demo uses a fixed clock, a two-hour simulated call delay, weekday 09:00–17:00 contact-local call windows, and Monday–Friday handoff counting. Live mapping, copy, prebuilt scope, call delays, holiday calendars and mailbox budgets remain launch inputs.
- A substantive reply holds the company and stops simulated work. The out-of-office preview applies a timed local hold and stops affected work. Tenant-specific pause and automatic resumption still need validation. Fresh provider coverage is simulated and independent by feed. An unresolved write stays uncertain until matching simulated readback arrives.
- The authenticated preview captures outcomes without placing calls or opening real contact channels. Public-source yield, CRM and historical Apollo sync, Sheets mirroring, live buyer notices and the live ramp remain in the approved rollout sequence.

## Clean-checkout handoff

The implementation lives on the local `calibre-preview` branch. The handoff verified a clean clone of the committed branch using Python 3.13, the pinned dependencies and a fresh PostgreSQL 17 cluster. Port 8000 was occupied by the previous preview. The README now documents `CALIBRE_PREVIEW_PORT`, and the seed command prints credentials independently of the server port.

| Command or flow | Result |
|---|---|
| `python -m pip install -r requirements.txt` and `python -m pip check` | Fresh virtual environment installed successfully with no dependency conflicts. |
| `python manage.py migrate` and `python manage.py demo` twice | All migrations applied. Both seeds reported 71 synthetic companies and 63 ready calls. |
| `python manage.py check`, `python manage.py makemigrations --check --dry-run` and `python manage.py test` | Zero system check issues, no migration drift and all 14 tests passed. |
| `PGDATABASE=calibre_replay python manage.py verify_preview` | Independent replay in a separate migrated database passed duplicate intake, three balanced SaaS pairs with unchanged opening assignments, exactly 63 US call tasks and zero UK call tasks, late reply cancellation, late accepted enrollment stopped after opt-out without redispatch, and suppression at three-month re-screening after a changed Apollo contact ID. |
| Chrome at `http://127.0.0.1:8001/` | Opened the Studio 17 company evidence and passing screen, started the simulated call, selected **No answer**, and saved once. Today showed **Outcome saved**, 62 calls in queue, one call logged, and an available next Start action. |
| `python manage.py runworker` and database readback | Exactly one outcome event, one simulated call touch, and one confirmed task completion with one attempt. The simulator marked the remote task completed. |

Apollo writes, event ingestion, coverage and readback remain simulated. No live tenant capability has been verified. Tenant permissions, controlled recipients, approved copy and mappings, sender and mailbox settings, and measured reply visibility remain live rollout gates.

## Screening policy update

`preview-2` removes the prebuilt workflow-scope check. Current Prebuilt screening checks resolved company identity, company HQ in the four sourcing markets, and evidence naming the target SaaS product. Current screening records list each check in plain language, including the evidence expected for commercial signals and the numerical Rescue thresholds. The commercial observations remain evidence flags supplied by the source fixture. This change introduced no hard revenue, headcount or spend minimum.

Run `python manage.py rescreen` after updating an existing preview database. It evaluates the latest stored evidence without rewriting original screens or opening assignments. Two runs against the local demo produced 71 current screens and retained 71 historical screens. All 17 tests passed, including legacy workflow scope handling and the company screening display.

## React and DRF architecture migration

The operator URL and API inventory is in the [migration plan](react-migration.md). Django retains sessions, CSRF, support admin, PostgreSQL, business services, jobs, outbox, and simulator. The React workspace renders Today, Pipeline, Company, Operations and sign-in using typed JSON responses. Existing eligibility, screening and execution services were carried over unchanged.

The DRF Today workflow passed PostgreSQL checks before the UI replacement. In Chrome through Vite, the demo operator signed in, expanded a call's evidence, started the simulated call, and saved **No answer**. Today showed 62 calls remaining and an outcome saved. A separate API read confirmed one logged call, the stored outcome, and one audit event. Pipeline, Company and Operations payloads were also confirmed through the Vite proxy. All 17 original tests and five API tests passed together before the obsolete template routes and HTMX bundle were removed.

The committed migration booted from a clean clone using the README, with a fresh virtual environment, a locked npm install and PostgreSQL 17. Django applied all migrations, loaded 71 synthetic companies and 63 ready calls, found no pending migrations, and passed all 19 final tests. The standalone preview replay passed all cases. TypeScript and the Vite production build passed. The clean build served both static assets, all four operator routes and Django admin. Chrome checked the compiled Pipeline query, Company evidence and roster, and Operations. The existing localhost preview was switched to the React build without reseeding its database. There are no migration blockers. All external activity remains simulated.

## Code quality pass

[Findings and module boundaries](code-quality.md) cover the Today workflow through DRF, its locked outcome service, and simulator completion. The pass fixed incorrect replay recognition and stale frontend queue counts. Today and Pipeline now load eligibility inputs in batches. The existing demonstration data returned 8 SQL queries for a full Today page and 4 for a full Pipeline page, excluding credential lookup. Tests confirm bounded queries as page size grows.

Verification passed with 21 PostgreSQL tests, no pending migrations, frontend lint and type checking, three frontend regression tests, and the Vite production build. Chrome showed the failure for a follow-up without a date and then saved one No answer outcome after a double-click. A separate API replay returned the same outcome. PostgreSQL contained one manual outcome and one confirmed simulated completion, with no invalid follow-up. Read-only checks on the existing preview preserved 71 companies, 142 screens, 64 work items and 70 audit events. All outbound activity stayed simulated.

## Five-tab CRM rebuild

The [parity matrix and implementation plan](crm-implementation.md) map the five included workbook gids and metrics A–P. Added the versioned import, CRM actions, synced activity, deal milestones, experiments and metrics to the existing Django and React app. The existing worker pulls simulated Apollo tasks, reconciles messages, and handles approved personalization and task completion through the outbox. The spreadsheet and Apps Script stayed read-only.

Verified the four record-tab header ranges and relevant Metrics formula ranges against the live workbook via read-only access. Synthetic fixtures expose historical date precision, broken formulas, manually entered experiment results, source provenance and unlinked identities. The [controlled Apollo checklist](crm-apollo-validation.md) records request shapes, access and tenant readbacks still required.

The clean checkout installed locked dependencies, applied all migrations, and passed the PostgreSQL suite, TypeScript, lint, frontend tests and the Vite build. `verify_crm_preview` on a separate fresh database confirmed that historical import created no outreach operations, and replayed the simulated Apollo task pull, one audited outcome, one outbox completion and explicit Qualified conversion.

Safari loaded Main CRM, Metrics A–P, the historical experiment, Activity Log and Opportunities. The operator recorded No answer in Today, then used Main CRM to open a Qualified opportunity. Running the worker confirmed one simulated task completion, one manual outcome and a separate conversion audit entry. The final suite passed 36 PostgreSQL tests, including historical opt-out preservation without queue writes and late reply ID deduplication.

## Next executable step

For CRM acceptance, migrate a fresh database and run `python manage.py verify_crm_preview`. Before separately authorized cutover, obtain the approved five-tab snapshot, remaining Apps Script handler shapes and controlled Apollo recipients, permissions and field IDs. Then execute the [CRM tenant validation checklist](crm-apollo-validation.md) and attach redacted fixtures and latency measurements. The local adapter is simulated.

## Local CRM startup and admin recovery

The terminal prompt showed an active virtual environment, but the shell resolved `python` to macOS Python 3.9. The README now uses the explicit project interpreter, and `manage.py` reports the interpreter mismatch before importing Django. Port 8000 was serving an older process and its database was missing the CRM migrations. Applied the migrations, loaded the synthetic CRM snapshot and restarted the loopback server on port 8000. Verified the existing admin credentials through the Django login form and read the seeded prospect through the authenticated CRM API. The separate verification database on port 8014 has its own accounts. For the next local restart, run `./.venv/bin/python manage.py runserver 127.0.0.1:8000` from the repository root.

## Independent operator confirmation removed

`preview-3` drops the shared independent-source check from offer screening. Canonical matching and specific Adobe operator, Drupal site, and Rescue publisher checks still apply. The 16 focused intake/API tests and all 38 PostgreSQL tests passed. Two local `rescreen` runs produced 72 current screens, retained 143 historical screens and preserved the existing opening assignments. Restarted port 8000 and confirmed the current and historical checks through the authenticated company API. On another stored preview, run `./.venv/bin/python manage.py rescreen` after updating the code.

## CRM campaign and experiment catalog

Added the Campaigns tab, backfilled CRM references into protected relationships, and connected the shared campaign and experiment dropdowns, attribution and drilldowns. The current localhost preview was migrated and restarted. Verified legacy values before and after the migration, all four statuses and a campaign-filtered lead in Safari, 40 PostgreSQL tests, frontend lint and type checking, three frontend tests and the Vite production build. Campaigns default to In preparation when imported historically. Use Campaigns to activate a campaign for new assignments and Tests/Experiments to choose eligible campaigns. See [campaign catalog behavior and verification](crm-campaigns.md).

## CRM country choices

Main CRM lead forms and filters use US, UK, Canada, Australia and Other. The filter recognizes existing stored codes and country names. Other covers recorded values outside the four named markets, and blank country remains unspecified. Stored historical values and verified HQ call eligibility are preserved. Safari verified both controls and the US filter. All 41 PostgreSQL tests, frontend lint and type checking, three frontend tests and the production build passed. Port 8000 serves the updated preview.

## CRM role choices

Added the eleven requested roles to lead forms and role filters in Main CRM, Activity Log, Opportunities and Metrics. Existing titles are preserved. Common full executive titles and VP match their equivalent options, and existing Metrics role-group links remain supported. Verified the lead form and filter choices in Safari. The focused catalog tests, all 42 PostgreSQL tests, frontend lint and type checking, three frontend tests and the production build passed. Port 8000 serves the updated preview.

## CRM lead status dropdown

Main CRM now uses the six existing lead statuses in its filter and under Change status on a lead. The same catalog feeds Log or convert. Saves use the audited CRM command, including the existing opportunity conversion. Safari verified both dropdowns. The focused API tests and all 43 PostgreSQL tests passed, including idempotent audited updates and conversion. Frontend lint, type checking, three tests and the production build passed. Port 8000 serves the updated preview.

## Today follow-ups and CRM notes

Today shows the buyer, linked company name, offer and due time in the browser's time zone. The call outcome picker omits Opted out and Needs review. Each newly logged call outcome stores a manual follow-up date except DNC, which records permanent call suppression. Settings stores the delay per operator in calendar days and defaults to three. An actual meeting date is retained in the activity log. Follow-up dates appear in Completed and set the next action on a matched CRM lead.

Main CRM adds dated, attributed notes through the existing idempotent action API. The Positioning migration drops the lead column and clears the named field from saved import evidence, staged snapshots and reviewed AI receipts. Legacy exports can still be imported, and their source rows keep their links to the original leads.

All 46 PostgreSQL tests passed, along with frontend lint, type checking, three frontend tests and the production build. Both independent synthetic replays passed, including exactly 63 US calls and zero UK calls. The existing local preview was migrated, retained its two CRM leads and reported zero Positioning columns or matching source rows. Port 8000 served the rebuilt Settings route. To apply this update to another stored preview, run `./.venv/bin/python manage.py migrate` and rebuild the frontend before restarting Django.

## Company intake in Main CRM

Removed the standalone Pipeline page and API. Company intake now records one identified Main CRM lead per canonical company in the same PostgreSQL transaction as intake. The migration reuses an existing linked lead where available, preserves any recorded Date Added and uses the original company creation date for other backfilled leads. Main CRM identifies those entries and offers a Company intake filter. Company details still show screening, evidence, the opening offer and the verified roster.

Main CRM sorts across pages by Next Action, Due Date, Date Added or Status. Date Added runs newest first by default, with missing values last. The local migration represented all 72 intake companies, created 71 CRM leads, and preserved both existing CRM leads plus all screening, enrollment, task, outbox and assignment counts. All 48 PostgreSQL tests, the frontend checks, and both fresh synthetic replays passed. The rollout replay produced 63 US call tasks and zero UK call tasks. To update another preview, run `./.venv/bin/python manage.py migrate`, rebuild the frontend, then open Main CRM and select Company intake.

## Experiment setup

The experiment editor generates sequential codes and uses the CRM campaign catalog and eleven named primary metrics. It omits the downstream, window and classifier inputs. New experiments use a 14-day outcome window. Each company assignment keeps its original measurement settings and contributes at most one outcome to its arm. Campaigns may be selected in preparation, and the enrollment service still requires an active campaign.

All 50 PostgreSQL tests and frontend checks passed. The local preview confirmed campaign selection, generated codes, a replayed creation request and the experiment detail response in a rolled-back transaction. No database migration was required. Open **CRM → Tests/Experiments → New experiment** to define a test using the current campaign catalog.

## CRM ICP fit field removal

Removed the ICP fit field from the lead UI, prospect API, PostgreSQL schema and import mappings. Old workbook and Apollo files can still be imported. Imports discard retired headings and their values. The migration kept the other named source cells and reduced older unlabeled Apollo row copies to formula-validation results because their column order did not identify the retired data.

All 51 PostgreSQL tests and the frontend checks passed. A separate PostgreSQL upgrade verified removal of populated values and checked that queued Apollo imports still apply valid rows and reject formulas. Migration `crm.0011` ran on the local preview. The authenticated list, detail and source endpoints showed the field absent, and all 73 local leads were preserved. To update another preview, run `./.venv/bin/python manage.py migrate`, rebuild the frontend and restart Django.

## Inline CRM editing and experiment cleanup

Main CRM supports inline updates for contact, status, next action, next action date, campaign, role, country and LinkedIn status. Enter or leaving the cell saves through the existing audited commands. The table includes a separate Add Note column and row buttons for opening a LinkedIn profile and converting a resolved lead to an opportunity. Unrecognized or missing roles display as Other. New lead creation no longer accepts a company label. Linked leads use their canonical company name, and archived names on unresolved leads are preserved for review.

Experiments use four statuses in the form and status filter. The editor requires the campaign selection, hypothesis, variants, primary metric, enrollment dates and status. Decision and Notes are optional. The migration removes Checkpoint and Eligibility text, redacts the corresponding source cells and maps legacy Running and Finished statuses to Active and Completed.

All 52 PostgreSQL tests and the frontend checks passed. Migration `crm.0012` preserved all 73 local leads and both historical experiments. The authenticated API checks confirmed the retired fields are absent. Open Main CRM and click a cell to try inline editing, or open Tests/Experiments to use the new status filter. To update another preview, run `./.venv/bin/python manage.py migrate`, rebuild the frontend and restart Django.

## LinkedIn Content

The weekly editorial workspace is available under LinkedIn Content. It uses the existing authenticated shell and worker, author-scoped PostgreSQL records and a deterministic offline provider. The clean preview prepared seven distinct dates twice, preserved release history and passed an authenticated loopback smoke covering evidence, revisions, approvals, schedule confirmations and private asset downloads. All 62 PostgreSQL tests and frontend checks passed. The browser access host was unavailable, so laptop layout, keyboard focus and clipboard interaction still need a manual check.

Use `./.venv/bin/python manage.py linkedin_demo --username preview` to seed a repeatable week and `./.venv/bin/python manage.py runworker --loop` to process new requests. The [LinkedIn Content notes](linkedin-content.md) map the commercial acceptance checks, show the startup commands and identify the remaining live provider and author review work.


## ChatGPT subscription for LinkedIn Content

Added local OpenAI direct OAuth, account model discovery, and separate research, writing and validation steps. Sol handles research and validation, with Terra assigned to writing. Public web research runs separately from author materials and records citation links as topic inputs. A dedicated worker runs the live editorial queue so model calls do not delay the simulator worker. The preview needs the owner’s one-time ChatGPT authorization and confirmation of credit settings before inference.

All 69 PostgreSQL tests and three frontend tests passed. Lint, TypeScript, build with Node 20 and the authenticated HTTP smoke passed. The browser access host was unavailable. Verification commands are `./.venv/bin/python manage.py test --noinput`, `./.venv/bin/python manage.py makemigrations --check --dry-run`, `npm --prefix frontend run lint`, `npm --prefix frontend test` and `npm --prefix frontend run build`. The next executable step is authorizing an eligible account on the loopback preview and verifying a synthetic batch and the account’s usage display. See [LinkedIn Content setup](linkedin-content.md#chatgpt-subscription-setup).

## Today Twilio dialer

The synthetic preview opens a call panel from Today with the canonical contact,
company evidence, campaign script and opener. It uses a PostgreSQL call ledger
and the existing Apollo simulator. The dialer writes the attempt-bound
disposition and exact agreed callback time through the existing outcome service.
An external task close does not discard wrap-up. The line guard survives reloads
and keeps ambiguous authorizations blocked. The provider code issues one
dial-bearing TwiML response per grant and uses a non-dial response for repeats.
The specific repeat response remains a controlled Twilio acceptance gate.

Call recovery, media and Apollo run independently. The simulation demonstrates
consent controls, private range playback, timestamped fixture segments and
coaching. The real media path uses local timestamped Whisper and optional
separately approved metered coaching. A deletion ledger protects against
republishing deleted assets after restore. A separate setting pauses new grants
while retaining recovery on an already approved provider account.

The full PostgreSQL suite passed 82 tests, including a 100-attempt simulated
fault run and the existing 63 eligible US calls and zero non-US regression.
Frontend lint, TypeScript, all three frontend tests and the production build
passed. The localhost HTTP smoke verified sign-in, the shell, an exact callback
and duplicate-save replay, simulated Apollo confirmation, byte-range audio,
coaching, and the Activity Log link. The browser automation host was
unavailable, so visual and keyboard checks are pending. The existing database
and live accounts were left unchanged.

On this Mac, Whisper.cpp 1.9.6 with the quantized English base model
processed 13.06 seconds of two-voice synthetic phone-band audio in 2.82
seconds. It returned five valid segment intervals with one word misheard.
A 65.31-second fixture transcribed in 7.20 seconds while five simulated
reconciliations took at most 53 ms and hang-up took 31 ms over localhost.
These timings cover synthetic audio and local simulation.

Next, follow [the commissioning steps](../README.md#controlled-provider-commissioning)
on an isolated database. Verify one allowlisted owned or consenting +31
destination, both legs, loss and replay behavior, and microphone recovery with
recording off. Separately verify US delivery and return routing, live
Apollo task and reply feed coverage, and approve media policy before enabling
these paths. Validate representative consented phone audio, provider media and
restore behavior before using real recordings.

## Networking Event Finder

Networking is available in the authenticated React workspace. Discovery uses
the operator’s explicit location and travel dates, with Sunday 09:00 local
refresh enabled by default. PostgreSQL enforces one scheduled operation and
one active run per owner and week. Pass-level history keeps the last checked
listings visible on partial failure, and Retry reuses successful passes.
Settings edits change only the fingerprints of affected search windows.
Django’s existing worker handles fixtures by default. Its Networking-only mode
can run the optional metered adapter separately.

The OpenAI adapter reuses the repository’s Responses transport. The repository
had no shared metered budget ledger, so Networking reserves each attempt
against a configurable daily cap before calling the provider. The default live
model is GPT-5.4 mini. The parser requires a matching provider citation on the
date extract and tracks whether web search opened the listing. It uses typed
JSON Lines pending a controlled check that the provider preserves citations
with Structured Outputs. Usage and safe failures are recorded by pass attempt.
Fixtures use reserved sample identities and the preview uses simulated Apollo.

The baseline passed 82 PostgreSQL tests. After implementation, migration
`networking.0001_initial` applied to an isolated PostgreSQL 17 database and
migration drift checks passed. The full suite passed 96 tests, including 14
Networking checks. Frontend lint, TypeScript, all six tests and the production
build passed. An authenticated Chrome smoke verified the three-event synthetic
week, source links, format filtering, Wednesday travel, and recovery of the
online pass. Desktop and 390 px captures were reviewed.

The [Networking preview instructions](../README.md#networking-preview) contain
the setup and verification commands. The next executable step is one
budgeted, online-only OpenAI run to confirm actual citation offsets, evidence
retention and metered usage. This environment supplied no API credentials.

## Calibre GTM Blog

The authenticated Blog workspace starts in Prelaunch. The fixture slate covers
all five offers and two standalone guides. The Free Fit Check, Prebuilt SaaS
Shortlist, and Drupal 7 articles are the three approved preview examples.
The Prebuilt article describes interest validation. Professional LinkedIn
imports carry the topic and reader context. Explicit outbound sharing creates a
reference in the LinkedIn material library pending that channel’s own review.
Blog style samples and guidance have their own version history.

Django owns article revision, claim review, approval, export, and publication
records. PostgreSQL enforces stage and cadence operation identity, sequential
revisions, one approval per revision, export identity, and linear publication
history. Source and asset versions record scope, provenance, permission, and
freshness. The reviewer checks exact wording against the approved excerpt and
recalculates supported arithmetic. An evidence change, failed claim, or expired
check holds handoff. A published version stays recorded while the next revision
is in review. Review packages label pending destinations. Production packages
require an approved host, recently confirmed destinations, current checks, and
available cleared assets. Crawlability, canonical URL, and sitemap checks are
recorded independently. Manual article measurements keep Search Console metrics,
CTA clicks, qualified inquiries, and attribution evidence. Use the first live
quarter as the baseline. [People-first content](https://developers.google.com/search/docs/fundamentals/creating-helpful-content)
[Search Console performance](https://support.google.com/webmasters/answer/10268906)

The fixture provider is the default. The optional OpenAI provider uses the
existing Responses HTTP transport. It saves the web-search response and
annotations before a separate strict JSON Schema extraction call. Search
results are research leads. Claim clearance requires a current, approved
excerpt that supports the exact wording. Retries reuse completed search and
keep the attempt records, token counts, search calls, and reserved cost
estimate. Configure `CALIBRE_BLOG_PROVIDER=openai`, `CALIBRE_BLOG_MODEL` if
overriding the default, approved `OPENAI_API_KEY` access, and positive daily
and per-attempt limits in `CALIBRE_BLOG_DAILY_MICROUSD` and
`CALIBRE_BLOG_ATTEMPT_MICROUSD` for the dedicated worker. The per-attempt
reservation should cover both calls and the allowed search usage.
[GPT-5.4 mini support](https://developers.openai.com/api/docs/models/gpt-5.4-mini)
[Responses web search](https://developers.openai.com/api/docs/guides/tools-web-search?api-mode=responses)
[Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses)

### Blog through a ChatGPT subscription

The local preview uses `CALIBRE_BLOG_PROVIDER=openai_chatgpt` (also configurable
as `[blog] provider = "openai_chatgpt"` in `.calibre-local.toml`). Run
`./.venv/bin/python manage.py runworker --blog --loop` for topic discovery,
drafting, and claim checks. Blog shares the ChatGPT account connection with
LinkedIn Content and requires its own opt-in. It uses the account's available
models and audits search citations and token counts. Fixture briefs remain
offline. [ChatGPT plan inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)

All 117 PostgreSQL tests passed, including the mocked Blog OAuth return,
independent opt-in, adoption of a pending API job, and streamed research and
extraction without an API key. Django found no migration drift. The next step
is to open Blog at `http://127.0.0.1:8000/blog/`, connect ChatGPT, confirm the
account's usage controls, and enable subscription usage. Create a new
professional brief and request a draft to verify the first authorized run.
Frontend lint, all six tests, TypeScript, and the production build passed.
The authenticated port-8000 smoke verified admin sign-in, the Blog provider
and the opt-in gate. The previous temporary PostgreSQL directory was
incomplete, so the local preview runs on a fresh PostgreSQL database with
synthetic fixtures.

### Blog preview verification

The fixture stages, retry checkpoints, and the Responses request/response
contract passed against PostgreSQL using mocked provider responses. The full
Django suite passed 109 tests, including 13 Blog tests. Django system and
migration drift checks passed. Frontend lint, TypeScript, all six tests, and the
production build passed. An authenticated Chrome smoke prepared and downloaded
the review Markdown, checked a destination, downloaded production Markdown,
and recorded a mocked publication at `blog.example.test`. The desktop article
and queue and the 390 px queue were inspected.

With the PostgreSQL settings from the [clean checkout setup](../README.md#start-from-a-clean-checkout),
run the following from the repository root. Start the server and worker in
separate terminals.

```sh
npm --prefix frontend run build
.venv/bin/python manage.py migrate
.venv/bin/python manage.py demo
.venv/bin/python manage.py blog_demo --username preview
.venv/bin/python manage.py runserver 127.0.0.1:8766
.venv/bin/python manage.py runworker --blog --loop
```

Open [the Blog queue](http://127.0.0.1:8766/blog/). On an isolated fixture
database, `.venv/bin/python manage.py blog_demo --mock-publication` exercises
the reserved website handoff and adds a synthetic inquiry snapshot.
Run `.venv/bin/python manage.py test gtm.blog --noinput` for the targeted
PostgreSQL checks or `.venv/bin/python manage.py test --noinput` for the suite.

The next executable live check is one approved, budgeted public Research,
Writer, and Fact Checker sequence with `.venv/bin/python manage.py runworker
--blog`, starting from a professional brief and a harmless primary source.
Confirm the provider citation offsets, the extraction schema, and token and
search usage before enabling cadence. Live API credentials and a spend
approval were unavailable for this milestone. Real publication also depends
on the redesigned website, checked destinations, and approved long-form
voice samples and sources. Website publication remains manual.

## Today and CRM operator fixes

Today opens the simulated dialer from **Start call**. The due-time column shows
the task time. The quota at the top uses completed and available due call and
LinkedIn tasks, capped at the 50-action daily target. Email shows confirmed
Apollo sends. GTM currently receives no scheduled email total for a quota.
The local configuration scoping the simulated dialer to the admin operator
lives in the ignored `.calibre-local.toml` file.

Main CRM uses one-line table headings, applies filter changes immediately,
and shows the most recently added note. Campaign assignments allow Active and
In preparation campaigns. Operators can select experiments configured for the
lead’s campaign. Preparation assignments can be saved before the active
experiment enrollment window. Existing A/B allocations and recorded touches
retain their history. Shared next-action choices cover lead edits, opportunity
edits, filters, and meeting disposition. Withdrawn is unavailable for new
LinkedIn status entries. Imported historical source rows are retained.
LinkedIn autolog records a previously sent connection request if the operator
confirms it while adding the first LinkedIn profile URL.

Screening lists intake results by offer and supports searching current or
historical decisions. Rejected without an offer filter lists companies with
only failed outcomes. Company detail retains the evidence and full screening
history. Main CRM search uses stored lead fields and PostgreSQL search over
attached evidence. Saved Apollo searches, storefront exports, public catalogs
and other sourcing routes remain rollout inputs for the five offers. [Source and screen by offer](outreach-playbook.md#2-source-and-screen-by-offer)

The Metrics endpoint now returns data rows. Current state contains Cash
Collected and Contracted Revenue, with Daily shown separately. The retired
fields, diagnostics, workbook comparators and drill-through links were removed
from Metrics. The four channel rows are Call, Email, LinkedIn and Inbound.
Opportunities expose the business fields for audited edits. Message variants
can be created in CRM and assigned per channel from a lead. A logged message
matching the assigned copy counts toward that variant. Correlated Apollo
replies carry the original message attribution.

LinkedIn Content offers Current week and Upcoming week. Networking applies the
online markets to online discovery, with the Netherlands, Bosnia and
Herzegovina, Serbia and Croatia included. In-person discovery uses the
operator’s location and travel dates.

CRM migration `0014` and Networking migration `0002` were applied to the
regular PostgreSQL database. The suite passed 113 PostgreSQL tests, including
the new quota, screening, assignment, note, variant and week checks. Frontend
lint, TypeScript, all six tests and the production build passed. An authenticated
Chrome check on port 8000 opened the simulated dialer from Today, exercised
automatic filters, verified the Metrics and Screening screens, selected
Current week and checked the Networking markets. The next live dependency for
an email quota is a verified Apollo source for upcoming sends.

## Dialer recording, openers and next prospect

New simulated calls start one recording at connection time and display the
recording status and stop control in the call panel. Recording replay preserves
the original asset. Controlled and live calls continue to use their configured
recording approval and consent flow. The media worker processes recordings for
the configured mode.

Campaigns expose an **Edit opener** action for the configured preview operator.
An edit saves a new preview script version. The operator can link an eligible
**Call opener test**, defined with Opener A and Opener B in Tests/Experiments.
The call ledger retains the opener and script version reserved for each attempt.
Preview scripts use a separate database uniqueness scope from provider scripts.

After saving an outcome, **Next prospect** displays the next eligible buyer,
company and role across the full due queue. **Dial** reserves that prospect
and starts the call directly from the card. The server rechecks eligibility
and the open-line and wrap-up guards at reservation.

The regular PostgreSQL database applied dialer migration `0004`. Authenticated
HTTP verified the campaign opener endpoint on port 8000. All 115 PostgreSQL
tests passed, including 45 dialer and CRM checks. Frontend lint, TypeScript,
six tests and the production build passed. The next executable step is to
save the campaign opener and link an optional call test from the Campaigns
page, then try it on an eligible synthetic call in Today.

## Software Rescue failure-first intake

Added Brave-first and Tavily Basic fallback discovery, PostgreSQL monthly
reservations, candidate deduplication, review and fix evidence, and the two
Rescue queues in Screening. A passing decision creates or links one
canonical Main CRM lead. Verified evidence can be imported through the
authenticated candidate endpoint, the Screening evidence panel, or the
operator command. Unknown exact headcount can pass with documented small
founder-led scale. Historical instability requires a complete six-month
automated source and at least ten negative written reviews, half technical.

Applied the Rescue migration on the local PostgreSQL preview and ran the
synthetic worker cycle. Verified one canonical Rescue CRM lead and zero
enrollments for its company. The full PostgreSQL suite passed 124 tests.
Django system and migration checks, frontend lint, all six frontend tests,
TypeScript and the production build passed. The live provider run remains pending approved
free-only credentials and usable primary evidence. Search snippets are
discovery inputs and do not count as verified reports. Route B remains
disabled. The next executable step is the read-only 50-search-per-provider
benchmark with vetted source evidence, then report measured yield against
the ten-per-day target. [Setup and evidence import](../README.md#software-rescue-preview)

## Local work database and Today quota

Switched the local port-8000 workspace to `calibre_gtm_work` and restored
the current clock. Preserved the demo in `calibre_gtm_preview`. Today now
shows the task-based quota without repeating the fixed 50-call target in the
activity summary. Verified that the work instance has an empty CRM and queue
with zero quota values through the authenticated API. All 11 workspace API
tests passed on PostgreSQL, along with frontend lint, tests, and build.
The next operating step is to add or preview-import the first work leads.

## CRM Offers catalog

Renamed the CRM tab and operator labels to Offers. Migration
`crm.0015_seed_builtin_offers` adds the five built-in offers in preparation
and links existing name matches in place. The tab shows qualification
criteria for each built-in offer, including the current Software Rescue
rules and the disabled historical route. CRM assignment, attribution and
opener history retain their existing record identities. Existing browser
links and API routes continue to resolve.

The 53 targeted PostgreSQL tests passed, along with frontend lint, all
six frontend tests, TypeScript, the build and migration drift checking.
Applied the migration to the local work database and verified the five
offers, criteria and dropdown options through authenticated HTTP. The next
operator step is to open CRM → Offers and select an offer on the first
work lead.

### Apollo intake for Free Fit Check and Prebuilt

Added API-only Company Search with a shared connector for both offers. Free
Fit Check sends the top-level Sales department range in the search request.
Prebuilt runs after Free Fit Check saves its daily results. Both check all
Apollo lists and Calibre identity, assignment and screening history before
TheirStack. Four authorized TheirStack slots fail over immediately on an HTTP
429 or exhausted credits. **Operations → Run screening now** requests the
full workflow. The optional weekday scheduler runs at 10:00 CET, fixed UTC+1.

Qualified companies create one CRM lead and one immutable offer assignment.
Rejected and needs-more-info companies are stored separately. The screening
and exclusion pages expose only company name and reason. Apollo sync manages
Qualified, Rejected and Needs more info and checks membership after writes.

Applied `saas.0001_initial` on isolated PostgreSQL. All 141 Django tests,
six frontend tests, lint, type checking and the production build passed.
The isolated worker smoke qualified 10 Free Fit Check and 10 Prebuilt
companies, confirmed 20 simulated list memberships and created zero outbound
work. The database checks ran with external network connections disabled
and spent no provider credits.

The next executable step is to apply the migration to the intended
PostgreSQL database, configure the authorized provider connection details in
the web and worker environments, and start `runworker --saas --loop`. The
Sales filter's REST behavior, the exact Apollo technology IDs for the
workspace and real data yield remain to be confirmed during the first
operator-initiated production run. See [company screening setup](saas-intake.md).

### Optional TheirStack accounts and budgets

Live intake accepts one to four authorized TheirStack keys and skips empty
slots without renumbering stored usage. An omitted or zero per-account
budget uses TheirStack's limits without an additional Calibre cap. A
configured positive budget and immediate rate-limit failover still apply.

All 20 SaaS tests passed on isolated PostgreSQL with provider network access
disabled. Migration checks found no changes. Local configuration validation
accepted the three configured slots without calling Apollo or TheirStack.
The next operating step is to restart the intake worker with the existing
live environment before manually starting a new run.

### Local SaaS settings at startup

Restarting Django or the SaaS worker from a shell that had not sourced
`.env` caused the workspace to keep using simulation. Both management
commands now load the local SaaS settings automatically. Explicit
shell settings take precedence. The loader does not run for tests,
migrations or other workers.

All 21 SaaS tests passed on isolated PostgreSQL with external connections
disabled. Restarted the local Django and SaaS worker processes and confirmed
the server responded on port 8000. Verified live configuration with three
TheirStack keys and scheduling off. The next step is to refresh Operations
and manually start the first live screening run.

### Cancellable Apollo intake and bulk TheirStack screening

Operations now cancels a queued or active run by run ID and generation and
marks it Incomplete. PostgreSQL saves fetched Apollo company pages and
the unprocessed queue outside CRM and screening decisions. The new archive
migration places old buffered rows in Held and preserves past decisions.
An unfinished run resumes saved work. A manual run after completion can
qualify another ten companies per offer on the same CET date.

Both offers share one company-list snapshot. Each Apollo Company Search
takes the full server-side exclusion filter and the exact offer technology
filter. Oversized exclusion filters and contradictory Apollo responses
stop the affected search. No People list reads or employer resolution
remain in the SaaS worker. The Apollo budget is shared across manual and
scheduled runs and remains configured by the operator.

TheirStack receives up to ten eligible domains per request, with the
batch size limited to the remaining qualification slots. Stored
verification results survive cancellation and process failure. An
ambiguous outcome goes to review without replay. Operations shows
request counts and reported and estimated credits. Unresolved list
updates stay pending until a subsequent run.

All 33 focused SaaS tests and all 158 Django tests passed on the existing
PostgreSQL instance using a separate test database and no external
connections. The migration drift check found no changes. Frontend
lint, six tests and the production build passed. The next operating
step is to apply `saas.0002` to the work database before starting the
updated server and worker. No running processes or ports were changed.

### Resolve missing Apollo company-list domains

Read the first usable company domain across the list row and its nested
organization. If it has none, read the saved Apollo account by ID once
per list refresh before searching for new companies. When the account
still has no website, tell the operator which company and list need
correction and keep the server-side exclusion requirement intact.

All 36 SaaS tests passed on PostgreSQL with external connections
disabled. No migration changes were detected. No service was started
or restarted. The next operating step is to restart the SaaS worker
and retry the affected screening run.

### Live Apollo list-exclusion compatibility

With operator approval, made two read-only Company Search requests on
Apollo's public API using API-key authentication. Both pinned the same
12 organization IDs using the documented query filter. The control
returned eight members of the selected company list and four
non-members. Sending the single-list `not_account_label_ids` array in
the JSON body of the second request returned zero members and all four
non-members. Both requests returned HTTP 200. Apollo did not return a
credit charge header.

This confirms the filter for one company list in the configured tenant.
The SaaS worker still uses domain exclusions. The next executable step
for a connector change is to verify a multi-list exclusion array and
replace the domain expansion only after confirming that broader case.
No company, list, CRM data, or service state changed during the test.

### Use native Apollo company-list exclusions

Company Search now sends the current company-list IDs in
`not_account_label_ids` in the JSON body. Calibre reads the list
directory once per run and omits people lists. Fresh discovery needs
no list-member enumeration, domain expansion or saved-account readback.
A company-only membership check still protects previously fetched
candidates that may have joined a list since their search.

A zero-credit Apollo directory read found three company lists with IDs
and six people lists in the configured workspace. The previous live
comparison verified one list. Multi-list request serialization and
behavior were tested offline only. All 36 focused SaaS tests passed on
PostgreSQL with external connections disabled and no migration drift.
No additional paid searches or service changes were made. The next
operating step is to restart the SaaS worker and run screening.

### Apollo company-list sync validation

The work database recorded HTTP 422 on two pending Apollo list updates.
Both candidates already had saved account IDs. Added Apollo's required
accounts modality to the add and remove list requests. Provider failures
now surface the provider, HTTP method and endpoint path without query
values or credentials.

All 38 screening tests passed on PostgreSQL with external connections
disabled. No migration changes were detected. No live writes or service
restarts were made. The next operating step is to restart the worker and
rerun screening so it retries the pending list updates.

### Screen both technologies and review missing Apollo facts

The existing TheirStack company batch expands Salesforce and Monday.com
in a single request. A dual match stays with the source offer, including
after cancellation and rediscovery. A sole alternate match can enter the
other offer after checking its numeric Apollo requirements. A result with
neither technology goes to Needs more info. A crossover missing required
Apollo facts goes to the separate Manual review page.

Manual approvals create the CRM record immediately and have their own
count. Manual decisions call neither provider. The next normal screening
run syncs queued decisions to Apollo. Each automatic offer keeps its own
10-company quota and saves unused candidates for later runs.

All 46 focused SaaS tests and all 171 Django tests passed on a separate
PostgreSQL test database with external connections disabled. The migration
drift check, frontend lint, six frontend tests and production build also
passed. The next operating step is to apply `saas.0003` to the work
database before starting the updated worker and server.

### Live Prebuilt empty-search diagnosis

On 2026-12-20, replayed the saved Prebuilt Company Search request with
operator authorization. Both requests kept the four HQ countries, the
300–1,000 employee range, all six company-list exclusions, and page 1
at 100 results. Apollo returned HTTP 200 in both cases. The saved
`monday_com` technology UID returned zero matches (request
`e54a254e-c82c-4736-9cf7-5c8746e20e69`). Changing only the UID to
`monday.com` returned 1,391 matches, with 98 organizations and two
accounts on the first page (request `b271bfae-8b32-4e08-8554-fe78ea6a5e20`).

Used two one-page requests within the three-credit authorization.
Apollo did not report the charge in a response header. No live writes
or service changes were made. The next connector change is to preserve
the configured `monday.com` UID on the wire and regression-test the
serialized request. The current normalizer converts periods to underscores.

### Trust Apollo search filters for the original offer

SaaS screening version 5 accepts Apollo search results even when the returned
HQ, employee count, Sales headcount or technology list is missing or conflicts
with the query. This also applies when an operator resolves a technology review.
The search filters, identity checks, exclusions, suppression and independent
TheirStack verification remain in place. A switch to another offer still
requires that offer's headcount criteria because the original query did not
apply them. Existing screening decisions and held rows remain unchanged.

All 54 SaaS tests passed on a separate PostgreSQL database with simulated
providers, including missing and contradictory responses, manual approval
and crossover cases. No migration is required. The next step is to restart
the screening worker and server with the updated code before the next run.

### Limit Apollo search pages only for scheduled screening

Manual starts and manual resumes bypass the daily page allowance. The first
manual resume of an incomplete scheduled run records its scheduled page count
and preserves its schedule identity, checkpoints and total page history.
Scheduled retries still share the original allowance until manual takeover.
The ten-company target per offer and provider safeguards remain in place.

All 56 SaaS tests passed on isolated PostgreSQL with simulated providers,
including budget isolation, a zero allowance, Prebuilt reservation and repeated
manual resumes. Django found no SaaS migration drift. Migration 0009 was applied
locally. Restart the server and screening worker with the updated code before
the next screening run. No live screening or outbound actions were performed.

### Exclude individual Apollo list matches

Discovery compares each returned company's labels against the list IDs saved
with the search. Matches are recorded as exclusions before TheirStack checks.
Other rows remain available for screening. Repeated-page errors still hold
the whole page.

On 2026-12-23 the original exclusion error held all 100 rows of Fit Check
page c95e5a44. Reclassified the saved response in one local transaction,
cleared the resolved page and Fit Check errors and marked the search request
complete. Verified four excluded and 96 waiting. The run remains incomplete
and the separate Prebuilt search exhaustion is unchanged. No provider calls
or screening runs were started.

All 57 SaaS tests passed on isolated PostgreSQL with simulated providers,
including a mixed 100-row page and a fully excluded response. No migration
is needed for this change. Restart the screening worker with this code before
the next authorized run. It will use waiting rows before fetching new pages.

### Verify Apollo sync against saved account lists

The [December 23 audit](apollo-exclusion-investigation-2026-12-23.md)
confirmed a discrepancy between four individual account labels and the
saved Qualified list. Verified the new reader on all 29 previously confirmed
accounts using three read-only saved-list requests. Sixteen Qualified and
nine Needs more info matched. Recorded the four missing accounts locally
as blocked with their prior timestamps and a receipt. Read-only checks of
the Operations summary and ledger returned exactly those four blocked
companies, with no automatic retry scheduled.

Every batch size now requires independent saved-list searches, complete
pagination and exact account membership. Operations links to unverified
and blocked results. Manual and scheduled screening recheck up to 100
older confirmations after new decisions. The added reads use zero-credit
Accounts Search and can extend worker runtime as the lists grow.

All 188 Django tests passed on isolated PostgreSQL. Regression coverage
includes partial writes, retry exhaustion, delayed membership, malformed
pages, stale confirmations and interrupted readback before removal.
Frontend lint, six tests, type checking, production build and git diff
checks passed. No schema migration is needed for this change.

Next, restart the application and screening worker with these changes
before authorizing reconciliation for the four accounts. Verify actual
list membership afterwards. No live repair, outbound action or deployment
was performed. The underlying Apollo inconsistency remains unresolved.

### Recover Prebuilt companies from the former HQ and headcount rule

On 2026-12-23, run `53457ef2-74eb-48ef-8e6b-ee2e02a51950` had 1,324
distinct Prebuilt companies across pages 1–14 held solely for “Missing or
invalid headquarters or headcount evidence”. Verified the original Monday.com,
location, employee range and six-list filters. No affected row had an excluded
list match in the saved response, decision, technology check or offer route.

With the worker idle, restored those rows to waiting in one local PostgreSQL
transaction. Verified exact ID equality against the worker's discovery queue
and confirmed 1,324 waiting across 14 pages after commit. Preserved all 67
identity reviews, the original search evidence and the incomplete run history.
No provider requests or screening jobs were started. Next, use the updated
worker on the next authorized screening run so the old hold is not reapplied.
The worker reads saved rows before requesting another Prebuilt search page.

### Clean local CRM for a new screening test

On 2026-12-23, reset the active local work database in one PostgreSQL
transaction. Preserved the sole admin login, framework metadata and five
built-in offer definitions. There were no suppression records or active runs.
Required historical screening evidence was copied and row counts verified in
the separate schema `calibre_screening_archive_20261223`, outside the active
application tables. Cleared sessions, active application records, logs, queues
and usage counters. No provider calls or remote changes were made.

Verified all 108 reset tables empty and the password hash unchanged. The work
scope reports idle, both offers at 0/10, zero saved rows, no requests, pending
syncs or usage. External lists and provider quotas still apply. Sign in again
with the existing account before the next test. No screening was started.

### Reload the SaaS worker and stop failed screening runs

On 2026-12-23 an older worker loaded before the screening changes processed
run 39704ec5. It held the first Fit Check page and fetched 14 Prebuilt
pages. The receipts show 15 Apollo searches and no TheirStack calls.
Stopped the old process. Preserved the original failure reasons, receipts
and the 67 identity reviews. Returned 96 Fit Check and 1,326 Prebuilt rows
to waiting and excluded four list matches. No paid searches were replayed.

The SaaS loop now launches a fresh process each cycle. A mid-run source
change blocks the next discovery or verification request. Failed provider
requests, uncertain verification and wholly unusable nonempty pages stop
both offers and persist a manual-resume requirement across scheduled days.
Normal final empty searches and individual exclusions remain distinct from
batch failure. Operations exposes the reason and Resume screening action.

All 195 Django tests passed on isolated PostgreSQL, including a failed later
page, fully held or excluded pages, worker reload and scheduled restart
prevention. Frontend lint, six tests, type checking, production build and
git diff checks passed. The replacement loop ran multiple idle cycles with
the same provider counts and the work run still paused. No migration is
required. Next, refresh Operations and use Resume screening only when ready
to spend credits. Saved inventory takes priority for each offer.

### Second local reset for screening guard tests

Archived the required evidence from run 39704ec5 in the separate schema
`calibre_screening_archive_20261223_39704ec5` and reset the active work
database in one transaction. Verified 108 empty tables, unchanged admin
credentials, five built-in offers and no suppressions. Stopped the duplicate
supervisor. One fresh-process SaaS loop remains. The work scope is idle with
scheduling disabled, zero runs, requests, local usage or pending syncs, and
both offers at 0/10 with no saved inventory. No provider call was started.
Next, sign in again and manually start the test when ready for live usage.

### Manual technology qualification from screening results

Screening results now link eligible technology reviews to a searchable
Manual company review queue. The queue includes unresolved technology checks
alongside crossover reviews. Evidence, actor, decision time, original result
and assigned technology are retained. Identity conflicts and suppression
still prevent qualification. Operator approvals count separately.

Verified the requested local Free Fit Check decision for avigilon.com,
including CRM campaign, original no-match evidence, removal from the review
queue and counts of eight automatic and one manual approval. Screening stayed
paused. Apollo sync remains pending until the worker resumes. No live API
calls were made. All 71 SaaS tests passed on PostgreSQL. Frontend lint,
six tests, type checking and production build passed. No migration required.
Next, refresh Operations to review other unresolved technology results.

### Choose the opening offer in manual review

Manual review and the Operations ledger now share explicit Free Fit Check
and Prebuilt buttons. The selected offer determines the assignment, CRM
campaign, software, route and manual count. Prior evidence and the source
search remain intact. Known conflicting size criteria block a switch.
Existing assignments are unchanged. No migration or live provider call
was needed.

All 73 SaaS tests passed on PostgreSQL, including both switching directions,
duplicate submissions and conflicting headcounts. All eight frontend tests,
lint, type checking, production build and diff checks passed. Refresh the
review page and select a pending company to see both buttons.

### Shared offer quota for manual and automatic qualifications

Both approval paths now count toward the same offer and screening run.
Operations displays manual approvals within the total. The worker rechecks
remaining slots after gathering candidates, and scheduled targets include
manual qualifications. Resuming a stopped run after midnight retains its
original quota and inventory.

Verified the December 23 paused run on December 24 using read-only PostgreSQL
queries. Free Fit Check showed 9/10 including one manual approval and 83
saved rows. The simulator reproduced the overnight resume with exactly one
domain sent, then stopped Fit Check at 10/10. All 74 SaaS tests, eight
frontend tests, lint, type checking, production build and diff checks passed.
No migration or live provider request was needed. The loop is running and
screening remains stopped. Review the uncertain receipt before manual resume.

## TheirStack response capture

Applied SaaS migration 0010 locally. Live batch attempts now retain the submitted filters, HTTP status and bounded response bytes before parsing. The authenticated batch detail links to the saved body without a provider replay. Existing screening rules, billing and historical decisions are unchanged.

PostgreSQL SaaS suite passed 77 tests, including unexpected domains, malformed JSON, HTTP decline, credential redaction, truncation and workspace isolation. Frontend typecheck, 8 tests, Ledger ESLint, targeted Ruff and migration checks passed. No live requests made. At the next normally scheduled screening, compare any uncertain results with the captured domains, aliases, pagination and technology slugs before changing matching rules.

## TheirStack diagnostic replay

On 2026-12-24 the requested three-domain production query (receipt 9c75b290) returned one company with both technologies. The two-domain control (f28402c3) removed the technology filter and kept expansion. Both omitted companies returned with is_recruiting_agency=true and zero indexed technologies, consistent with [TheirStack's agency exclusion](https://theirstack.com/en/product-updates/2026-02-13-exclude-recruiting-agencies-technology-signals). Both HTTP 200 bodies were saved and read back. Provider charges were 3 and 6 credits. Original decisions and check results were preserved. The free catalog confirmed both slugs and distinguished Salesforce from Sales Cloud. Next step is to evaluate independent evidence for these coverage gaps before any qualification change.

## Internal corporate ownership exclusion

Added a local ownership check to both offers and the shared qualification path. PostgreSQL SaaS suite passed 81 tests with simulated providers, including mixed and wholly owned batches, duplicate identity handling, parked reviews and crossovers. Targeted Ruff and git diff checks passed.

Applied the pending inventory rule locally while the run remained paused. 59 observations mapped to 58 unique automatic rejections. All were excluded without CRM creation, with 56 decisions pending normal sync and two missing domains. A repeat pass changed zero rows. Historical approvals and manual rejections remain intact. No live API calls were made for this change. Next step is to review the four previously qualified companies with parent evidence separately before any retrospective CRM changes.

## Retrospective ownership review

At the operator's request, disqualified all four previously qualified subsidiaries through local CRM status actions and recorded failing ownership screens. Original assignments, evidence and prior decisions remain available. Added ownership reasons to two existing list exclusions. A fresh PostgreSQL read verified zero active prospects with recorded parent ownership, four disqualified prospects with no next action, Free Fit Check 8/10 and Prebuilt 5/10. Screening remains paused. The four updated decisions await the normal Apollo sync. Verify rejected-list membership after screening is resumed.

### Editorial voice defaults · 27 December 2026

New Blog voices use editable guidance for decision stories, explainers and
business cases. The references are [Joel on leadership](https://www.joelonsoftware.com/2019/03/28/the-next-ceo-of-stack-overflow/),
[Joel on rewrites](https://www.joelonsoftware.com/2000/04/06/things-you-should-never-do-part-i/), [Wait But Why](https://waitbutwhy.com/2024/02/vision-pro.html)
and [Collaborative Fund](https://collabfund.com/blog/why-were-investing-in-dr-maxs/).

New default LinkedIn voices choose among buyer positioning, evidence-led
opinion and practical instructions. Activity feeds were restricted, so the
references were [April Dunford on competition](https://www.aprildunford.com/post/positioning-and-competition),
[Rand Fishkin's public LinkedIn writing](https://www.linkedin.com/in/randfishkin)
and [Justin Welsh on LinkedIn](https://justinwelsh.me/essays/optimize-your-linkedin-for-2024).
The preview seed carries the preferences forward. No reference text is stored
as author evidence. Existing voices and prior revisions stay unchanged.
The configured local database had no saved voices in either channel.

All 35 PostgreSQL tests passed with `.venv/bin/python manage.py test gtm.blog gtm.linkedin --keepdb`.
The tests cover Blog revision history and LinkedIn writer inputs. No migration
is required. Next, with a connected writing provider and cleared material,
review one unpublished draft per channel for tone. Fixture copy is scripted.

### 2026-12-27 · Independent ownership comparison

Applied PostgreSQL migration 0011. Added scoped checks, evidence and request history, a public-source worker, reviewer controls, a manual release gate and an isolated HTML comparison command. Enforced mode remains off. Regular intake retains the previous parent rejection policy. No keys added, no deployment and no live screening or sync calls during the audit.

The ownership-2 report covers 67 prior audit rows. Of 65 ownership claims, Avigilon was confirmed from its About and Privacy pages and Motorola Solutions operating evidence. 60 require review and four await retry (Brightmine, HydraFacial, Lionsgate and RecruitMilitary). Two technology-only cases were outside scope. Automatic coverage is 1.5%. Rules were refined against cached data from this sample, so this is not a blind accuracy test. SEC and Companies House were skipped without configuration. The comparison used zero paid credits. Read-only PostgreSQL checks found unchanged candidate totals of 65 rejected, 21 qualified and five in review, with the same sync breakdown and no new Apollo sync batch.

Checks passed with 96 PostgreSQL SaaS tests, eight frontend tests, frontend build, targeted ESLint and Ruff, migration drift check and git diff whitespace check. Next run the isolated comparison command after cooldowns expire, inspect unresolved cases and validate rules against a fresh labeled sample before considering enforcement. Do not apply the comparison to historical CRM or Apollo records.

## 28 December 2026 · LinkedIn quote cards

- Added Classic Dark, a private 1600 × 1600 PNG renderer with pinned Pillow 12.2.0, fontTools 4.63.0 and bundled Inter Regular and Bold. Applied `linkedin.0002_quote_cards` to preview PostgreSQL. Django checks and the migration drift check passed.
- Added one optional visual profile per voice, automatic previews through the existing worker, up to three hook suggestions, independent editing, manual regeneration and private downloads. The existing writer can supply up to 15 words in its normal response. Offline suggestions are extractive. Rendering needs no external service.
- Applying a confirmed preview creates a new revision with the original copy, evidence and claim candidates. Generated Materials stay out of the research pool. Historical assets survive subsequent changes. The [operator notes](linkedin-content.md#quote-cards) cover exact recovery and the manual cleanup command.
- Inspected six synthetic reference renders at mobile width. Local measurements over 30 renderer calls gave a median of 77 ms and a 95th percentile of 258 ms. The first seven renders took 459 ms combined. An authenticated loopback preview with seven ready synthetic slots generated a card in 288 ms, applied it, reviewed it and approved it. The preview, download and applied asset bytes matched.
- All 12 Vitest tests, lint, type checking and the production build passed. The frontend tests cover rendered profile and preview controls, restoration, stale data and word counts. The browser access host was unavailable and the Safari fallback expired. The next check is to open a synthetic week in a connected browser, verify the dialog at mobile and desktop widths, use keyboard navigation and download the exact PNG. No live outbound, publishing, deployment or merge occurred.
- All 231 Django tests passed on a fresh isolated PostgreSQL database, including reference-image comparisons, worker recovery, two concurrent requests for one render, owner isolation, approval reset and scheduled replacement. A prior repeat with `--keepdb` lacked the five seeded CRM offers. Use a fresh migrated database for the full suite so seed-dependent tests see the initial catalog.

### LinkedIn weekly generation controls (28 December 2026)

- Stopped the queued January 4 run in preview PostgreSQL before its first step. Weekly review now offers Stop generation while queued, running, waiting or retrying. Run now resumes unfinished work through the existing editorial worker. A stopped week stays stopped across worker scans.
- The batch lock serializes stops with step completion. An in-flight provider request may finish externally. Its result is discarded, including after a restart, using the step status and increasing attempt number. No migration is required for stopping.
- All 30 LinkedIn Django tests passed on isolated PostgreSQL. All 10 LinkedIn frontend tests, type checking and the frontend build passed. Next check on an offline fixture week with the worker running is to stop during writing, refresh and resume from the first unfinished draft.

## 28 December 2026 · Writing libraries

Applied linkedin.0003_revision_style_writingstyle to preview PostgreSQL and ran
`./.venv/bin/python manage.py install_styles admin`. Verified three enabled
profiles per channel and both admin voice versions advancing to v2 with the
old guidance removed. The original versions remain intact. The stopped
January 4 week had no steps and stays stopped. A manual resume will capture
the current library before writing.

LinkedIn Materials links the supplied feeds and five indexed public posts
per author. Blog Materials links the four articles, with both Joel Spolsky
pieces under one style. Analysis and optional approved samples live separately
from evidence. Reference refresh is a manual review. Profile edits create
owner-scoped versions. Topic matching selects one eligible profile per brief,
with a deterministic tie break and an optional week or article override.
The writer and reviewer share frozen style inputs. Up to two additional
writing and checking passes can address style findings. Each connected pass
uses provider quota.

Passed 49 Django tests for Blog and LinkedIn on PostgreSQL, 20 frontend
tests, type checking, production build, ESLint, targeted Ruff, migration
drift and whitespace checks. Verified mocked writer and reviewer payloads,
disabled styles, history, repeated imports, stopped-run compatibility and
correction limits. No publishing, outbound, deployment or merge.

Live tone acceptance remains open. The local admin uses the LinkedIn fixture
and Blog subscription usage is disabled. After authorization, compare three
unpublished versions of one synthetic brief per channel using each style
override. Check openings, reasoning, specificity, endings, originality and
author identity against the saved style snapshot. Inspect layout in-browser
and verify manual reference refresh and history. Scripted fixtures cannot
establish writing quality.

### LinkedIn generation availability (28 December 2026)

- Stopped the unused January 4 sample job. Weekly generation now requires enabled ChatGPT access. Only tests and the explicit demo command opt into fixtures. The simulator worker skips historical sample jobs. An unstarted stopped week switches to ChatGPT on manual restart.
- Weekly review explains disabled access and refresh failures. It shows the editorial worker command after 30 seconds queued or overdue for retry, or five minutes running without progress. These thresholds indicate delays and cannot confirm process health.
- All 36 LinkedIn Django tests passed on isolated PostgreSQL and 12 LinkedIn frontend tests passed. Type checking and the production build passed with a bundle size warning. Verified the worker flags with Django command help. No live generation or outbound activity was started.
- Next step is to enable LinkedIn subscription usage after verifying credit settings, run `./.venv/bin/python manage.py runworker --editorial --loop` from the repository root and select **Run now** for January 4.

### LinkedIn research source recovery (28 December 2026)

- Confirmed the January 4 ChatGPT run failed on its first public research attempt. The original response was not retained, so the exact missing field is unknown. LinkedIn now requests the web search source list and prefers inline citations, falling back to separately labeled HTTPS sources from completed search actions for topic discovery only.
- Missing completed search, empty text and missing usable links now report separate errors. All 38 LinkedIn tests passed on isolated PostgreSQL with mocked provider responses, including a failed research retry, duplicate and invalid links and a prose-only link.
- No live request was retried. The editorial loop was absent at the last check. Start it with `./.venv/bin/python manage.py runworker --editorial --loop`, click **Run now** for January 4 and inspect the public research links in run history.

### Drupal 7 website screening · 28 December 2026

Implemented [CSV and URL screening](drupal-screening.md) in Operations and Screening. The dedicated PostgreSQL worker verifies final-property evidence, evaluates cited site content, saves review history and releases up to ten freshly verified buying organizations per weekday at 10:00 fixed CET when enabled. Candidate rows own leased jobs. Only release writes company and immutable opening-offer records. A hidden version requires dated operator documentation. Ambiguous company names go to review. The AI provider and public-site reader remain simulated by default. The controlled worker refuses a fixed preview clock.

The first broad runs were affected by shared worker files changing during tests and a reused test database missing seeded offers. A fresh PostgreSQL run passed all 273 tests. After the final provider and review changes, 43 focused PostgreSQL tests passed. Coverage includes a 10,000-site replay, 100 synthetic classifications, a threaded worker, three concurrent releases capped at ten, zero enrollments and tasks, refresh and rollback, robots restrictions, mocked AI usage and evidence validation. The Drupal migration is applied locally with no drift. All 25 frontend tests, production build, targeted ESLint, Ruff, Django checks and whitespace checks passed. Vite reported a shared bundle size warning.

Next run the sample in the operator guide with `.venv/bin/python manage.py runworker --drupal --loop`. Keep scheduled release off until the separately authorized pilot on about 100 independently labeled sites confirms version accuracy, review volume, company identity and costs. That pilot requires an approved reader contact, model pricing, runtime credentials and positive spending limits. No real websites or paid AI requests were used for preview verification. No live outbound, deployment or merge.

### Revenue Intelligence preview (28 December 2026)

- Replaced the CRM Metrics view and retired its report implementation after synthetic reconciliation. Kept the old URL redirect and workbook import support. Added PostgreSQL evidence revisions, operational event projections, a financial ledger, screening audits, a 69-entry measurement catalog, scenario planning, buyer and seller commitments, alert history, workspace badges and the measurement-only worker. See [operating instructions](revenue-intelligence.md).
- A positive binding first engagement counts once per buying company. The sprint opens January 3 Amsterdam time, with January 4 through May 21 as the 100 weekdays. Collection, delivery, first $50,000 implementation and annual implementation bookings are independent. Elapsed 24/7 response and staffed performance are separate. Provider acceptance never establishes inbox placement.
- Applied the measurement migration and ran one local measurement sweep. PostgreSQL regression run passed 273 tests. Subsequent targeted runs passed 51 CRM and measurement tests and 20 measurement tests after the final alert change. These suites overlap. Both synthetic preview verification commands run in the test suite. Frontend passed 25 tests, type checking, build and lint with a main bundle size warning. Django checks, measurement migration drift check, Ruff and whitespace check passed. An early test run recreated the default Django test database. Later runs used separately named test databases.
- Provider reconciliation uses offline evidence, manual records and imports. New live read-only adapters remain gated. Scenario estimates require operator assumptions. No automated experiment winner decision. Historical operational attributes are limited by original capture precision. Representative volume testing, real snapshot reconciliation and interactive browser validation remain open. No live outreach, deployment or merge.
- Next executable check is to run the measurement-only loop on a disposable PostgreSQL preview, open CRM → Revenue Intelligence on desktop and mobile, replay the synthetic cases in the operating instructions and compare against a representative authorized export before connecting read-only data sources.

### LinkedIn streamed search completion (29 December 2026)

- PostgreSQL confirmed attempt two failed during public research. The worker was running. The previous parser discarded search lifecycle events and inspected only the final response. The original stream was unavailable, so the exact provider response remains unknown.
- LinkedIn now reconciles completed search events, output items and citation annotations after successful stream completion. An explicit failure overrides an earlier completion for the same call. Missing completion errors include the research model and counts without logging prompt or response text.
- All 56 LinkedIn and Blog tests passed against isolated PostgreSQL with mocked provider requests. All 12 ChatGPT tests passed again after extracting the merge helper. Automatic approval review blocked the potentially paid live diagnostic. No live request was sent.
- Next verification requires restarting the existing editorial loop to load the parser and retrying January 4 with Run now. Inspect the public research receipt or the new model and call counts.

### LinkedIn weekly briefs (29 December 2026)

PostgreSQL confirmed that the January 4 ChatGPT run saved five research links. The weekly brief request failed three times before writing. The original provider reason was discarded. LinkedIn now asks for JSON in the prompt without the separate JSON mode option and still validates all outputs locally. Stream failures report the operation, model and recognized error categories without storing raw provider messages. This compatibility change remains unverified against the live account.

All 58 LinkedIn and Blog tests passed on isolated PostgreSQL with mocked requests, including checkpoint reuse, quota handling and error redaction. Ruff and whitespace checks passed. No live retry or publishing. After approval for subscription use, restart the existing editorial loop with `./.venv/bin/python manage.py runworker --editorial --loop` and resume January 4 with **Run now**. Verify the saved research stays at three attempts and check brief and draft counts.

### LinkedIn writer recovery (29 December 2026)

- Paused the January 4 automatic retry by marking the run failed while retaining its failed step and 19 completed records. PostgreSQL confirmed nine drafts, eight reviews and only the first style revision for draft eight remaining in the writing stage. The original malformed response was discarded, so its exact syntax is unknown.
- The writer requests a full replacement object for revisions. The parser handles common formatting errors locally, ignores commentary and pauses on unrecoverable JSON or contract errors. Weekly review shows the saved count and Resume generation. The existing worker selects unfinished items.
- All 44 LinkedIn Django tests passed on isolated PostgreSQL, including a simulated resume with 19 unchanged checkpoints and only one revision and two remaining reviews requested. All 13 LinkedIn frontend tests passed. Build, type checking, Ruff and whitespace checks passed with a Vite bundle size warning. No live retry was made.
- Restart the editorial loop to load the new code and use Resume generation for January 4 when ready to use subscription capacity for remaining work.

### Rule-based contact discovery · 30 December 2026

- Implemented the [synthetic contact discovery workflow](contact-discovery.md) for Fit, Prebuilt, Drupal and Rescue. One current relevant buyer with an eligible opening channel can be ready. Preference follows versioned role hierarchies, commercial context and documented responsibility. Channel availability determines the applicable contact separately. Forecast 120 eventual call attempts independently of telephone credits. New dual-qualified SaaS companies wait for an atomic balanced pair. Existing assignments are preserved.
- Added transactional triggers, the Rescue assignment bridge, leased contact processing, evidence snapshots, identity aliases, deferred enrichment, simulated receipts and budget controls. The CRM shows buyer evidence, actions and alternatives. Operations includes budget, strategy, backfill and performance views. The discovery worker never releases outreach. Applied the new GTM, contacts and SaaS migrations locally. Django found no migration drift.
- A fresh full PostgreSQL regression run passed 306 tests. A subsequent overlapping focused run passed 47 tests, including masked identities, pending telephone lookups, handoff preparation and stale employment. The 100-company demo produced 100 ready companies and zero enrollments, tasks or outbound operations. Enqueueing 10,000 synthetic assignments twice produced 10,000 jobs. Earlier runs exposed outdated fixture assumptions, missing seed rows in a reused database and the SaaS source-change guard when worker files were being edited. Repeated the regression run with a fresh database and stable worker files.
- After the final centralized-purchasing change, all 21 contact tests passed on PostgreSQL, including a linked parent subsequently suppressed. All 29 frontend tests passed, including rendered recommendation and dashboard checks. Type checking, frontend build and lint, targeted Ruff and whitespace checks passed. Vite reported a large shared chunk. These test suites overlap the earlier checks.
- The production Apollo transport is isolated from the preview worker. Real account access, live result reconciliation, external employment evidence collection and production channel release remain outstanding. Call-first and call-only configurations currently assess contact readiness. The existing execution workflow remains email-first. No live requests, real enrollments, production tasks, deployment or merge.
- Next run the documented demo on a disposable database and review company detail and Operations in the browser. Before any separately authorized live pilot, validate tenant scopes, phone result shapes, independent evidence and budget handling against approved provider samples. Audit ten companies before extending to fifty.
