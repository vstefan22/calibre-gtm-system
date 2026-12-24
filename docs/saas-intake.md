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

Each TheirStack request covers up to ten companies, bounded by the source offer’s remaining qualification slots. The request filters for Salesforce OR Monday.com and expands both. A company omitted from a complete result is marked Needs more info. This cannot distinguish a company absent from TheirStack from one lacking a detected signal. Neither outcome is proof of non-use. Partial evidence is marked uncertain. Completed results do not expire. A company using both stays with the offer that sourced it. A company detected using just one can qualify for the corresponding offer if the recorded Apollo facts meet its criteria. Calibre reuses the stored signals when switching offers or resuming a run. Operations shows provider requests and reported or estimated credits.

**Operations → Manual company review** shows crossover companies with missing headcount evidence. Open **Review offers** and check the listed facts before selecting an offer or disqualifying. Qualify adds the company to CRM immediately and counts separately from the automated quota. Disqualify records the rejected decision outside the CRM. The review action makes no provider calls. The worker can sync the decision independently of discovery.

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
TheirStack result. Manual approvals are separate from automatic targets.
While screening is stopped, Apollo list updates wait for manual resume.
