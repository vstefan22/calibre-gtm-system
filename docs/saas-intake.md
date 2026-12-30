# Apollo company screening

**Operations → Company screening → Run screening now** queues Free Fit Check and Prebuilt. Each manual run can qualify 10 new companies per offer. A new manual run can add another batch on the same date after completion. The weekday schedule fills the first 10 per offer at 10:00 CET, fixed UTC+1.

**Run screening now** ignores the daily Apollo page allowance, even when resuming an incomplete scheduled run. Manual searches can spend additional credits and do not reduce the scheduled allowance. The worker still tracks every page and enforces the 500-page search ceiling per offer and TheirStack credit limits.

**Automatic stop.** A failed discovery request, an uncertain or declined verification, or a nonempty Apollo page where nobody reaches technology screening stops both offers. This includes pages made entirely of exclusions, duplicates, holds or identity reviews. Mixed pages continue with eligible companies. A successful verification with no technology match counts as screening. A normal empty final search ends only that offer.

The stop persists across worker cycles and scheduled days. Operations shows the reason and **Resume screening**. Investigate before resuming. No automatic screening retry or account switch follows an error. Resume uses saved rows first and may make paid requests if additional screening is needed. An already dispatched provider request cannot be recalled. Post-screening list synchronization retains its own retry rules.

Click **Cancel screening** on the same control to stop further requests and mark the run Incomplete. A page already in flight is saved on arrival. **Operations → Apollo candidates** shows fetched company data and filters separately from screening results and CRM. The next run consumes previously saved eligible companies before requesting a new Apollo page. Completed TheirStack checks are reused. If a sent request ended without a known result, the company goes to review.

Apply the schema with `.venv/bin/python manage.py migrate` and rebuild the frontend with `npm --prefix frontend run build`. Start and stop your own local server and intake worker. The worker command is:

```sh
.venv/bin/python manage.py runworker --saas --loop
```

The SaaS loop launches a fresh Django process for each cycle. Shell overrides still take priority over the local environment file. Changes to screening code or settings during processing stop the run before the next discovery or verification request. If a child process crashes, the supervisor exits with an error. Correct the problem before restarting the command. The supervisor itself must be restarted when its own launch code changes.

The default mode uses database-backed synthetic Apollo and TheirStack data. The tests create their own fixtures in a separate PostgreSQL database.

## Production configuration

Set the secrets in the local Git-ignored `.env` or pass them through the worker and web process environment. Django’s `runserver` and `runworker --saas` load the SaaS settings from `.env` at startup. Explicit shell variables override the file. Both processes must use the same mode, database and Apollo tenant. Set these values before asking the production worker to run:

| Environment variable | Value |
|---|---|
| `CALIBRE_SAAS_MODE` | `live` to use Apollo and TheirStack. The default is `simulation`. |
| `CALIBRE_SAAS_APOLLO_KEY` | Apollo credential scoped for Company Search and saved account and list reads and writes. |
| `CALIBRE_SAAS_APOLLO_TENANT` | Stable identifier for the authorized Apollo workspace. |
| `CALIBRE_SAAS_APOLLO_SALESFORCE_UID`, `CALIBRE_SAAS_APOLLO_MONDAY_UID` | Exact Apollo technology IDs for Salesforce Sales Cloud and Monday.com. |
| `CALIBRE_SAAS_APOLLO_DAILY_PAGES` | Positive daily Company Search page allowance shared by both offers during scheduled screening only. Use at least two if both offers need a fresh page. One page returns up to 100 companies. |
| `CALIBRE_SAAS_THEIRSTACK_KEY_1` through `CALIBRE_SAAS_THEIRSTACK_KEY_4` | At least one authorized TheirStack credential. Use the numbered slots in failover order and leave unused slots blank. |
| `CALIBRE_SAAS_THEIRSTACK_CREDITS_1` through `CALIBRE_SAAS_THEIRSTACK_CREDITS_4` | Optional per-account monthly credit caps. Blank or `0` uses the account's TheirStack limits without an additional Calibre cap. |
| `CALIBRE_SAAS_SCHEDULE` | Set to `1` for weekdays at 10:00 CET, fixed UTC+1. Leave unset for manual runs. |

Keep preview in simulation. In live intake mode, new discovery uses the Apollo Company Search API. The operator tested list exclusion and the minimum Sales headcount filter in Apollo and accepted the results. The Run screening now button can perform company searches, credit-bearing technology checks and company list updates. It creates no messages, enrollments or outreach tasks.

Calibre manages three status lists, **Calibre · Qualified**, **Calibre · Rejected** and **Calibre · Needs more info**. Only when a new search is needed, the worker reads the company-list IDs from Apollo and sends them directly in `not_account_label_ids` in the Company Search JSON body. Discovery does not enumerate list members or require their websites. If a returned account carries a label ID from the search exclusion list, the worker marks only that company excluded and continues screening the rest of the page. Saved candidates retain the discovery-time exclusion. A later addition to an Apollo list will not exclude them locally. Local CRM records, suppression, existing decisions, identity conflicts and pending routes are checked again. Sync may independently read the managed lists to verify writes. People lists and employer lookup are outside this workflow.

Each TheirStack request covers up to ten companies, bounded by the source offer’s remaining qualification slots. The request filters for Salesforce OR Monday.com and expands both. A company omitted from a complete result is marked Needs more info. This cannot distinguish a company absent from TheirStack from one lacking a detected signal. Neither outcome is proof of non-use. Partial evidence is marked uncertain. Completed results do not expire. When both are detected, check the other offer’s headcount criteria. Retain the original offer if only it qualifies. Hold missing evidence for review. Place dual qualifiers in the balanced pool until another company and capacity for both offers are available. Randomize orientation and commit both assignments together. Existing assignments are unchanged. A company detected using just one can qualify for the corresponding offer if the recorded Apollo facts meet its criteria. Calibre reuses the stored signals when switching offers or resuming a run. Operations shows provider requests and reported or estimated credits.

**Operations → Manual company review** shows crossover companies with missing headcount evidence. Open **Review offers** and check the listed facts before selecting an offer or disqualifying. A manual qualification adds the company to CRM immediately and fills a slot in the selected offer’s screening run. Disqualify records the rejected decision outside the CRM. The review action makes no provider calls. The worker can sync the decision independently of discovery.

## Operations and recovery

For the original offer, the worker relies on the Apollo search filters for HQ, employee count, Sales headcount and technology. TheirStack independently checks technology. Companies routed from a Prebuilt search still need Sales headcount evidence because that search does not apply the Sales filter.

Follow **Operations → TheirStack batches → batch → company** to see every submitted domain, its original Apollo page and position, verification attempts, decision and synchronization history. Legacy requests without member records are labeled unknown. **Inventory** filters by company, offer, decision and processing state. The Needs more info view accepts operator evidence for identity-resolved technology reviews. Held observations and unresolved identities require evidence resolution before they can enter screening. No automated refresh spends credits.

Each verification request reserves up to three credits per submitted domain. A definitive decline releases the reservation. The request receipt records reported cost when available, otherwise an estimate. Unresolved dispatches keep the reservation. Do not replay them. A worker restart converts interrupted checks into review outcomes. An Apollo search without a stored page blocks further discovery for that run until its receipt is investigated.

The decision and pending sync state commit together. Sync resolves up to 100 accounts, groups additions by target and removals by obsolete memberships, and requires readback. Recovery runs independently for pending or due work. After pending decisions, manual and scheduled screening runs recheck up to 100 of the oldest confirmations at least 24 hours old. Sync-only retries skip this sweep.

For each membership check, the worker searches each of the three saved account lists independently by list ID. Each page holds up to 100 accounts. At current sizes a check takes three zero-credit Accounts Search calls. A batch with additions normally takes six reads including the check before writing. Removing an obsolete managed label requires a verified destination and another read afterwards. Larger lists take more pages. These calls run after CRM intake and add time to the worker. They do not consume the paid Company Search budget.

**Operations → Apollo sync** shows the expected status, last confirmation or next check and per-company evidence. An unverified result is waiting for retry. A blocked result needs operator review. Check the saved list by ID before reconciling. An individual account label alone cannot establish membership. **Apollo sync → company → Reconcile Apollo membership** queues a versioned check without starting discovery. Unrelated lists are preserved. Automatic failures back off and stop after five attempts. Authentication failures and identity conflicts require intervention.

Before upgrading, stop the screening worker, back up PostgreSQL, run migrations and rebuild the frontend. Resume only after web and worker use the same schema. Historical batches and decisions are retained. Do not reverse the additive migrations on a populated database without preserving new history.

## Verify locally

Run `.venv/bin/python manage.py test gtm.saas --noinput` against PostgreSQL. The provider transport tests intercept requests before network I/O. The worker tests use reserved `.example` domains, a database-backed Apollo simulator and scripted TheirStack responses.

### Manual technology decisions

Open **Operations → Manual company review** and search by company or domain,
or follow the offer link in **Screening results**. Choose **Review technology**,
record the evidence and its source, and choose **Qualify for Free Fit Check**,
**Qualify for Prebuilt** or **Disqualify**. Both offers are available regardless
of the original search. Verify the chosen technology and any missing destination
headcount facts. Known conflicting headcounts block a switch. Once qualified,
the opening offer is fixed. The CRM records approvals immediately and retains the original
TheirStack result. Manual approvals are included in the qualified total and shown as a subset. With eight automatic and one manual qualification, a target of ten leaves one domain for the next TheirStack batch. A stopped run keeps its quota and saved inventory when resumed on a later day.
While screening is stopped, Apollo list updates wait for manual resume.

## Reviewing TheirStack responses

Open Screening history → TheirStack batches → a batch. Expand Submitted TheirStack filters to see the domains, technology slugs and limit. View raw TheirStack response opens the saved body as plain text in a new tab. Compare returned domains, aliases, technologies and pagination to the member decisions. Reviewing a batch makes no provider calls.

Migration 0010 stores one response per live HTTP attempt alongside the existing receipt. The worker saves readable success and HTTP error bodies before JSON parsing, up to the existing 16 MiB limit. The batch flags truncation and redaction of an echoed bearer key. Transport headers are excluded. Treat bodies as private provider data. The authenticated workspace can retrieve them on demand while the receipt is retained. Older attempts, simulated checks and failures without a readable response have no capture. Never replay a paid request to fill this gap automatically.

## Parent ownership

For both SaaS offers, Calibre checks saved company and nested organization fields before TheirStack. A distinct owned_by_organization_id, parent organization ID or name, or a distinct ID in owned_by_chain causes local exclusion and automatic rejection. The reason identifies the parent when available. An account owner, a CRM parent account, empty fields or a self-reference alone do not establish corporate ownership. Missing ownership evidence cannot establish independence.

The worker checks existing pending inventory on screening start and new pages after saving discovery. A final check prevents manual qualification or crossover qualification. Exclusions are visible in Excluded companies and rejections in Screening results. The normal rejected-list sync applies to eligible identities. Existing suppression, CRM conflicts, previous decisions and list exclusions remain protected. A page with no candidates reaching verification still triggers the spending safeguard.

### Ownership verification

Open **Operations → Ownership verification** at `/screening/ownership/`. Inspect the claim, source links, excerpts, failures, retry status and operator history. An unavailable page is inconclusive. The checks only investigate flagged companies.

Set `CALIBRE_SAAS_OWNERSHIP_MODE` consistently for web and worker processes. Apply migration 0011 first. Restart the supervisor when installing this change.

- `disabled` is the default. Regular intake retains the existing Apollo parent rejection. The ownership screen displays stored comparisons read-only.
- `comparison` collects independent evidence alongside the existing policy. Normal intake still runs the prior rejection rule. Use the isolated command below for historical comparison without executing intake.
- `enforced` holds flagged inventory before technology screening. The SaaS loop starts a separate research process. Confirmed operating control leads to rejection. An unresolved company remains blocked. Reviewers may keep it held, request another check, correct the parent, disqualify or release with an explanation. Release permits ordinary screening for up to 90 days, subject to existing safeguards. It does not qualify the company. Resume a paused run separately. When unresolved inventory blocks progress, intake stops before requesting another discovery page.

Use the local private reports directory and the prior audit if available. The reference file is read only at report generation. Omit both `--queue` and `--research` for a database-only report. Repeat with `--research` after retries become due. The disabled supervisor will not process retries. Use `--replay-cache` for offline re-evaluation of completed first-cycle comparison jobs.

```sh
CALIBRE_SAAS_OWNERSHIP_MODE=comparison .venv/bin/python manage.py ownership_audit \
  --queue --research \
  --reference .private-media/reports/disqualification-review-2026-12-26.html \
  --report .private-media/reports/ownership-comparison-2026-12-27.html
```

Research uses company and parent websites, GLEIF and Wikidata. SEC access requires `CALIBRE_SAAS_OWNERSHIP_CONTACT` and Companies House requires `CALIBRE_SAAS_COMPANIES_HOUSE_KEY`. Both are optional and skipped visibly when absent. Public requests use a per-cycle budget of 24, cached pages for seven days and robots policies for one day. Transient failures on unverified claims can retry after five and thirty minutes, subject to provider cooldowns and remaining request budget. Inspect the request log before interpreting gaps. Keep the generated HTML private.
