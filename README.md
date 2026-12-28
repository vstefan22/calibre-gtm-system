# Calibre GTM preview

Calibre uses a React and TypeScript workspace, a Django REST Framework API, and PostgreSQL. Django owns sessions, screening, routing, task transitions and the outbox. The database-backed Apollo simulator handles preview activity. The app has no live outbound adapter or activation switch.

## Start from a clean checkout

Use Python 3.13, PostgreSQL 17 command-line tools and libpq, and Node.js 20.19+ or 22.12+. On Homebrew, add `$(brew --prefix postgresql@17)/bin` to PATH. Run the following in the repository root.

```sh
python3.13 -m venv .venv
. .venv/bin/activate
./.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build

export CALIBRE_DB_DIR="$(mktemp -d /tmp/calibre-preview.XXXXXX)"
export PGHOST="$CALIBRE_DB_DIR" PGPORT=55439 PGUSER=calibre PGDATABASE=calibre
initdb -D "$CALIBRE_DB_DIR" -U "$PGUSER" -A trust --no-locale -E UTF8
pg_ctl -D "$CALIBRE_DB_DIR" -l "$CALIBRE_DB_DIR/server.log" -o "-h '' -p $PGPORT -k $PGHOST" start
createdb
cat > .calibre-local.toml <<EOF_LOCAL
preview_time = "2026-12-07T16:00:00+00:00"

[database]
host = "$PGHOST"
port = "$PGPORT"
name = "$PGDATABASE"
user = "$PGUSER"
EOF_LOCAL

./.venv/bin/python manage.py migrate
./.venv/bin/python manage.py demo
./.venv/bin/python manage.py runserver "127.0.0.1:${CALIBRE_PREVIEW_PORT:-8000}"
```

Django serves the React build and API from [one local origin](http://127.0.0.1:8000/). Use the operator credentials printed by `demo`. If port 8000 is occupied, set `CALIBRE_PREVIEW_PORT=8001` and open [port 8001](http://127.0.0.1:8001/). The private PostgreSQL socket and fixed preview clock are stored in the git-ignored `.calibre-local.toml`. Once it exists, the commands below work from the repository root in any terminal. The explicit virtual-environment path bypasses shell aliases that can select macOS Python 3.9 even when the prompt shows `(.venv)`.

- **Today** starts with 63 actionable calls, the 50-call target, and one held task with a reply reason. Open the linked company for screening evidence, then use **Start call** to record a simulated outcome. Change the automatic follow-up delay under **Settings**.
- **Main CRM** lists company intake alongside imported and manually entered leads. Search for `community archive` and open the lead's screening evidence to inspect the Drupal 7 checks. Click **Next Action**, **Next Action Date**, **Date Added** or **Status** to sort across pages. Click an editable value to change it, then press Enter or leave the cell to save.
- **Operations** shows simulator feed timestamps, SaaS allocation, uncertain writes, and pending stops or cancellations.
- Django’s support [admin](http://127.0.0.1:8000/admin/) uses its existing staff permissions. Use `./.venv/bin/python manage.py createsuperuser` for an admin account or `./.venv/bin/python manage.py changepassword admin` to reset an existing admin account. User accounts belong to the configured PostgreSQL database. A separate verification server can have different credentials. If the local server is already running on port 8000, use that server and skip the second `runserver` command.

Run `./.venv/bin/python manage.py runworker` to reconcile an outcome. Use `./.venv/bin/python manage.py runworker --loop` for repeated simulator cycles. After stopping Django and the worker, stop the temporary cluster with `pg_ctl -D "$CALIBRE_DB_DIR" stop`.

## Frontend development

Start Django on port 8000, then run `npm --prefix frontend run dev` in another terminal. Open [Vite](http://127.0.0.1:5173/). Vite proxies `/api/`, `/admin/` and `/static/` to Django under the browser’s origin, so the same Django session and CSRF rules apply. To use a different backend port, set `CALIBRE_API_ORIGIN=http://127.0.0.1:8001` when starting Vite. After editing the frontend, run `npm --prefix frontend run build` and restart Django to serve the new build directly.

## Verify

```sh
./.venv/bin/python manage.py check
./.venv/bin/python manage.py makemigrations --check --dry-run
./.venv/bin/python manage.py test
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
```

The test runner creates and removes its own PostgreSQL database. The independent rollout replay uses a separate fresh database and the PostgreSQL CLI environment from setup:

```sh
createdb calibre_replay
PGDATABASE=calibre_replay ./.venv/bin/python manage.py migrate
PGDATABASE=calibre_replay ./.venv/bin/python manage.py verify_preview
```

For stored preview evidence from an older screening version, `./.venv/bin/python manage.py rescreen` appends current results while retaining screening history and opening assignments.

See the [code quality notes](docs/code-quality.md), [migration and API map](docs/react-migration.md), [implementation progress](docs/implementation-progress.md) and [Apollo validation checklist](docs/apollo-tenant-validation.md).

## Five-tab CRM preview

The workspace's **CRM** link opens Main CRM, [Revenue Intelligence](docs/revenue-intelligence.md), Tests/Experiments, Activity Log and Opportunities. The main preview setup above also works for the CRM. To load the five-tab synthetic snapshot and pull the matching simulated call into Today, run:

```sh
./.venv/bin/python manage.py migrate
./.venv/bin/python manage.py crm_demo
./.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Open [Main CRM](http://127.0.0.1:8000/crm/main/) and use the local preview credentials. The command appends the synthetic CRM fixture to the current preview. For its isolated acceptance conditions, use it on a fresh PostgreSQL database with the documented preview clock. Use `./.venv/bin/python manage.py crm_demo --history-only --snapshot-out /tmp/calibre-crm-snapshot.json` to see the history-only segment and save a synthetic input you can examine in Import preview. The destination file must be new.

Use **Add note** beside a lead in Main CRM to record a dated note in its recent activity and in **Activity Log**. Run `./.venv/bin/python manage.py runworker` after saving a call outcome to reconcile its simulated Apollo completion. The explicit **Edit status / Convert** action opens the Qualified opportunity. **Activity Log** shows both operations separately.

For the automated flow from a fresh database:

```sh
createdb calibre_crm_verify
PGDATABASE=calibre_crm_verify ./.venv/bin/python manage.py migrate
PGDATABASE=calibre_crm_verify ./.venv/bin/python manage.py verify_crm_preview
./.venv/bin/python manage.py test
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
```

The [parity checklist](docs/crm-implementation.md) records the source anchors. The [controlled integration checklist](docs/crm-apollo-validation.md) lists the separate live credentials and tests.

## LinkedIn Content preview

After configuring the local PostgreSQL database and starting the application, run:

```sh
./.venv/bin/python manage.py migrate
./.venv/bin/python manage.py linkedin_demo --username preview
./.venv/bin/python manage.py runworker --loop
```

Open [LinkedIn Content](http://127.0.0.1:8000/linkedin/). The demo prepares a week using synthetic material and the offline editorial provider. Approval and manual scheduling confirmations are separate. See the [editorial handoff and acceptance checks](docs/linkedin-content.md).

## Today dialer preview

Use the PostgreSQL demo setup with `CALIBRE_DIALER_MODE=simulation` and the
configured dialer operator. After upgrading an existing preview, run migrations
and rebuild the frontend. On **Today**, select **Start call** on an eligible
synthetic row and select **Dial**. Recording starts when the simulated call
connects. After saving the outcome, **Next prospect** shows the buyer and company
with a **Dial** button. The test WAV is a tone with labeled synthetic transcript
and coaching fixtures.

Open **CRM**, **Offers**, and **Edit opener** to edit the offer’s opener
and optionally link a test. In **Tests/Experiments**, select **Call opener test**
and enter Opener A and Opener B for the offers it covers.

Run these in separate terminals with the same preview environment.

```sh
./.venv/bin/python manage.py run_dialer --loop
./.venv/bin/python manage.py run_dialer --media --loop
./.venv/bin/python manage.py runworker --loop
```

The first process recovers call and recording state. The second downloads and
processes media. The third reconciles simulated Apollo completion. Agreeing a
callback stores the exact instant and zone in Today and the call review. After
hang-up, results can be saved while independent jobs continue. **Resume call**
surfaces an interrupted call or unsaved wrap-up, including outside the current
queue filter. **Call review** and the Activity Log expose only the operator's
own media. The existing manual Start and Outcome workflow remains available.

### Controlled provider commissioning

Production credentials, policy and destinations are provisioned separately.
Use an isolated PostgreSQL installation, a voice-enabled US caller ID and a
controlled Twilio App. Do not copy real CRM data into the controlled fixture.
For a dedicated synthetic test task, an operator can map the canonical synthetic
contact to an owned or consenting destination and a dedicated active campaign
with an enabled `CallScript` in Django admin. The server requires that exact
number in `CALIBRE_DIALER_TEST_NUMBERS`. Keep the account's geographic permissions
and caller ID appropriate for the owned US and +31 checks. Run the +31 integration
check and US carrier/return-call check separately.

- Set `DJANGO_SECRET_KEY`, `CALIBRE_DIALER_MODE=controlled`,
  `CALIBRE_DIALER_OPERATOR`, `CALIBRE_DIALER_SCOPE` and the comma-separated
  `CALIBRE_DIALER_TEST_NUMBERS` only in the controlled installation. Use
  `CALIBRE_TWILIO_ACCOUNT_SID`, `CALIBRE_TWILIO_APP_SID`,
  `CALIBRE_TWILIO_KEY_SID`, `CALIBRE_TWILIO_KEY_SECRET`,
  `CALIBRE_TWILIO_AUTH_TOKEN` and `CALIBRE_TWILIO_CALLER_ID` through the local
  secret environment. With debug disabled, serve the built assets through the
  trusted local web server.
- Set `CALIBRE_DIALER_PUBLIC_ORIGIN` to the stable HTTPS origin with no trailing
  slash. Preserve the public Host and original URI. Allow POST only under
  `/twilio/voice/`, `/twilio/progress/<attempt>/` and
  `/twilio/recording/<attempt>/`. Configure default 404 both at the tunnel and in
  the app. Leave the TwiML App's voice fallback unset or use a response with no
  dial instructions. Use the supported Twilio helper for signature validation.
- Controlled tests can compare a 409 replay response (default) and empty TwiML
  with `CALIBRE_DIALER_REPLAY_RESPONSE=empty`. Capture a lost response and replay
  during an established call. Both cases must produce at most one PSTN leg. The
  selected response must preserve established audio. Empty child readback after
  an issued dial requires a terminal parent and operator review of provider
  evidence before using **Clear reviewed setup**.
- Start controlled tests with recording off. Approve an exact disclosure,
  policy version, withdrawal rules and retention before setting
  `CALIBRE_DIALER_RECORDING_POLICY` and `CALIBRE_DIALER_RETENTION_DAYS`. Use a
  tested `ffmpeg` and `whisper-cli` on PATH and set
  `CALIBRE_DIALER_WHISPER_MODEL` to the approved local model file. Benchmark
  audio alignment and transcription on actual test recordings. Speaker labels
  remain unknown in this implementation. For approved external coaching, set
  `CALIBRE_DIALER_AI_APPROVED=1`, `CALIBRE_DIALER_OPENAI_KEY` and
  `CALIBRE_DIALER_COACHING_MODEL` separately.
- Live activation is a separate approval. Set `CALIBRE_DIALER_PAUSED=1` to
  pause new dial grants while retaining provider recovery. Validate the real task and reply
  feeds required by the existing eligibility policy before using
  `CALIBRE_DIALER_MODE=live` with `CALIBRE_DIALER_LIVE_APPROVED=1` and a verified
  replay response. The repository's default worker remains the simulator. The
  narrow Apollo adapter uses staff-verified `ApolloBinding` records and can
  be run with `manage.py run_dialer --apollo --loop` after isolated tenant
  validation and separate approval through `CALIBRE_DIALER_APOLLO_APPROVED=1`
  and the `CALIBRE_DIALER_APOLLO_TENANT` and `CALIBRE_DIALER_APOLLO_KEY`
  environment variables. Provider reads and writes target the frozen task ID.
  It leaves uncertain outcomes visible and does not search for a replacement.

### Media recovery and restore

Set `CALIBRE_DIALER_MEDIA_ROOT` to a private persistent directory and
`CALIBRE_DIALER_DELETION_ROOT` to a private deletion ledger outside the
directory you overwrite when restoring audio. Use encrypted storage and an
approved separate encrypted backup. Take a consistent PostgreSQL dump and a
copy of verified WAVs and the current deletion ledger while the media worker
is paused. Run `manage.py audit_dialer_media` to produce a private checksum
manifest before backup and to audit the restored files. Keep the current
deletion ledger when restoring older snapshots. A restored installation starts
with provider actions disabled. Rotate the dial-grant signing secret by
changing the installation secret before rearming, and reconcile provider logs
and dispositions through the backup gap. Retry missing media by exact Recording
SID inside the approved provider retention window. Purge expired backups and any
derived exports under the approved retention policy.

## Networking preview

Complete the PostgreSQL setup under [Start from a clean checkout](#start-from-a-clean-checkout).
With the isolated preview environment active, seed the upcoming week before
starting the worker.

```sh
./.venv/bin/python manage.py migrate
./.venv/bin/python manage.py demo
./.venv/bin/python manage.py networking_demo --username preview
npm --prefix frontend run build
./.venv/bin/python manage.py runserver 127.0.0.1:8765 --noreload
```

In a second terminal with the same PostgreSQL settings and preview clock, run
`./.venv/bin/python manage.py runworker --networking --loop`. The standard
`runworker --loop` also handles Networking fixtures. Open
[Networking](http://127.0.0.1:8765/networking/) and sign in with the local demo
credentials. The seeded week shows Maastricht before Wednesday, Banja Luka from
Wednesday, and an earlier online result. Open its mock evidence on the card or
choose **Retry search** to rerun the online pass while keeping both physical results.

```sh
./.venv/bin/python manage.py test gtm.networking --noinput
./.venv/bin/python manage.py makemigrations --check --dry-run
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

The OpenAI adapter uses the existing Responses transport. The default preview and
CI provider is `fixture`. For a controlled metered check on an isolated database,
set `CALIBRE_NETWORKING_PROVIDER=openai` on both Django and the dedicated worker.
Supply an existing `OPENAI_API_KEY` through the local secret environment and set
`CALIBRE_NETWORKING_DAILY_PASSES=1`. Disable Sunday refresh and choose Online in
the discovery preferences before queueing one manual refresh. Run
`./.venv/bin/python manage.py runworker --networking` once. The request reserves
its pass against the daily UTC cap before it starts. `CALIBRE_NETWORKING_MODEL`,
`CALIBRE_NETWORKING_TOOL_CALLS`, `CALIBRE_NETWORKING_OUTPUT_TOKENS` and
`CALIBRE_NETWORKING_SEARCH_CONTEXT` configure provider limits. Review the
`ProviderAttempt` row for observed model, token counts, tool calls and errors.

The default model supports hosted web search. The adapter parses typed records
and requires a matching provider URL citation on each accepted date extract.
A recorded open action distinguishes an opened page from a cited listing.
Commissioning still needs to confirm citation offsets and evidence retention
for the configured account before enabling regular metered searches.
[Model support](https://developers.openai.com/api/docs/models/gpt-5.4-mini) ·
[Web search](https://developers.openai.com/api/docs/guides/tools-web-search) ·
[Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) ·
[API pricing](https://developers.openai.com/api/docs/pricing)

## Software Rescue preview

Apply migrations and run one offline discovery cycle against PostgreSQL.

```sh
./.venv/bin/python manage.py migrate
./.venv/bin/python manage.py runworker --rescue
```

Open [Software Rescue screening](http://127.0.0.1:8000/screening/?offer=rescue)
in the local preview. The fixture run produces a qualified example and
candidates awaiting evidence. Use **View evidence** to inspect the original
links and qualification history. **Import verified evidence** accepts the same
JSON as `manage.py rescue_sources --evidence CANDIDATE FILE` and the authenticated
`POST /api/rescue/CANDIDATE/` endpoint. Imports can supply partial updates.
For example, this adds one verified finding. Use the same normalized failure
phrase for independently verified reports of the same defect.

```json
{
  "reports": [{
    "source": "vendor-community",
    "external_id": "thread-231-comment-17",
    "author": "community:customer-27",
    "url": "https://support.rescue-studio.example/thread/231",
    "published": "2026-12-18",
    "kind": "issue",
    "excerpt": "Payment completes but my order disappears.",
    "technical": true,
    "failure": "checkout drops paid orders",
    "consequence": "Customers cannot retrieve orders they paid for."
  }]
}
```

The remaining accepted fields are `product_url`, `publisher`, `buyer`, `active`,
`commercial`, `shopify`, `active_users`, `engineering` and `fixes`. Publisher,
buyer, activity, and commercial evidence include `source` and `evidence`.
Publisher evidence also includes `name`, `domain`, `country`, `independent`,
and either `employees` or `small_founder_led`. Buyer evidence includes `name`
and `role` (Founder, CTO, or Product lead). Commercial evidence requires a
`kind` of `paying_customers`, `paid_transactions`, or `paid_contract`.
Fix records include `failure`, `source`, and a verified `released` date when
available. Discovery snippets stay separate from these verified facts.

For an approved read-only pilot, configure `CALIBRE_RESCUE_DISCOVERY=live`
and dedicated free-only provider credentials in `CALIBRE_RESCUE_BRAVE_KEY`
and `CALIBRE_RESCUE_TAVILY_KEY`. Set Brave additional spend to zero and
disable auto-reload. Keep Tavily on its free plan with paid overages off.
Use `manage.py rescue_sources --benchmark` for the matched benchmark and
`manage.py runworker --rescue --loop` for daily discovery. Search providers
surface discovery links. Operators or approved evidence pipelines verify
the original customer reports and publisher facts before importing them.
Use `manage.py rescue_sources --catalog ios FILE` or
`manage.py rescue_sources --catalog android FILE` with an extracted snapshot
or a shortlisted copy. Route B stays inactive until reliable automated
six-month coverage is established. The Rescue worker creates no
enrollments, tasks, or outbound messages.
