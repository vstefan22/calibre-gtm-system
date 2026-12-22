# Apollo company screening

**Operations → Company screening → Run screening now** queues Free Fit Check and Prebuilt. Each manual run can qualify 10 new companies per offer. A new manual run can add another batch on the same date after completion. The weekday schedule fills the first 10 per offer at 10:00 CET, fixed UTC+1.

Click **Cancel screening** on the same control to stop further requests and mark the run Incomplete. A page already in flight is saved on arrival. **Operations → Apollo candidates** shows fetched company data and filters separately from screening results and CRM. The next run consumes previously saved eligible companies before requesting a new Apollo page. Completed TheirStack checks are reused. If a sent request ended without a known result, the company goes to review.

Apply the schema with `.venv/bin/python manage.py migrate` and rebuild the frontend with `npm --prefix frontend run build`. Start and stop your own local server and intake worker. The worker command is:

```sh
.venv/bin/python manage.py runworker --saas --loop
```

The default mode uses database-backed synthetic Apollo and TheirStack data. The tests create their own fixtures in a separate PostgreSQL database.

## Production configuration

Set the secrets in the local Git-ignored `.env` or pass them through the worker and web process environment. Django’s `runserver` and `runworker --saas` load the SaaS settings from `.env` at startup. Explicit shell variables override the file. Both processes must use the same mode, database and Apollo tenant. Set these values before asking the production worker to run:

| Environment variable | Value |
|---|---|
| `CALIBRE_SAAS_MODE` | `live` to use Apollo and TheirStack. The default is `simulation`. |
| `CALIBRE_SAAS_APOLLO_KEY` | Apollo credential scoped for Company Search and saved account and list reads and writes. |
| `CALIBRE_SAAS_APOLLO_TENANT` | Stable identifier for the authorized Apollo workspace. |
| `CALIBRE_SAAS_APOLLO_SALESFORCE_UID`, `CALIBRE_SAAS_APOLLO_MONDAY_UID` | Exact Apollo technology IDs for Salesforce Sales Cloud and Monday.com. |
| `CALIBRE_SAAS_APOLLO_DAILY_PAGES` | Approved daily Company Search page allowance shared by both offers and manual runs. Use at least two if both offers need a fresh page. One page returns up to 100 companies. |
| `CALIBRE_SAAS_THEIRSTACK_KEY_1` through `CALIBRE_SAAS_THEIRSTACK_KEY_4` | At least one authorized TheirStack credential. Use the numbered slots in failover order and leave unused slots blank. |
| `CALIBRE_SAAS_THEIRSTACK_CREDITS_1` through `CALIBRE_SAAS_THEIRSTACK_CREDITS_4` | Optional per-account monthly credit caps. Blank or `0` uses the account's TheirStack limits without an additional Calibre cap. |
| `CALIBRE_SAAS_SCHEDULE` | Set to `1` for weekdays at 10:00 CET, fixed UTC+1. Leave unset for manual runs. |

Keep live discovery disabled. CALIBRE_SAAS_DISCOVERY_VALIDATED defaults to false. Before authorizing live use, test a known included and excluded company, multiple lists, contact-list isolation, Sales boundaries, exact technology IDs, TheirStack OR plus expansion, bulk identity matching and complete managed-list readback in the intended tenant. Confirm quotas and charges separately. The guard blocks live company search only and does not turn off other integrations. Keep preview in simulation. The button starts company searches, credit-bearing technology checks and company list updates. It creates no messages, enrollments or outreach tasks. Search and list synchronization use the Apollo REST API. The Sales department filter and account-specific provider responses have only been verified offline.

Calibre manages three status lists, **Calibre · Qualified**, **Calibre · Rejected** and **Calibre · Needs more info**. Only when a new search is needed, the worker reads the company-list IDs from Apollo and sends them directly in `not_account_label_ids` in the Company Search JSON body. Discovery does not enumerate list members or require their websites. Saved candidates retain the discovery-time exclusion. A later addition to an Apollo list will not exclude them locally. Local CRM records, suppression, existing decisions, identity conflicts and pending routes are checked again. Sync may independently read the managed lists to verify writes. People lists and employer lookup are outside this workflow.

Each TheirStack request covers up to ten companies, bounded by the source offer’s remaining qualification slots. The request filters for Salesforce OR Monday.com and expands both. A company omitted from a complete result is marked Needs more info. This cannot distinguish a company absent from TheirStack from one lacking a detected signal. Neither outcome is proof of non-use. Partial evidence is marked uncertain. Completed results do not expire. A company using both stays with the offer that sourced it. A company detected using just one can qualify for the corresponding offer if the recorded Apollo facts meet its criteria. Calibre reuses the stored signals when switching offers or resuming a run. Operations shows provider requests and reported or estimated credits.

**Operations → Manual company review** shows crossover companies with missing headcount evidence. Check the listed facts before selecting **Qualify** or **Disqualify**. Qualify adds the company to CRM immediately and counts separately from the automated quota. Disqualify records the rejected decision outside the CRM. The review action makes no provider calls. The worker can sync the decision independently of discovery.

## Operations and recovery

For Free Fit Check, a match from an Apollo search that required at least 50 Sales employees is sufficient Sales evidence when Apollo omits the exact count. An explicit count below 50 still blocks the result. Companies routed from a Prebuilt search still need Sales headcount evidence because that search does not apply the Sales filter.

Follow **Operations → TheirStack batches → batch → company** to see every submitted domain, its original Apollo page and position, verification attempts, decision and synchronization history. Legacy requests without member records are labeled unknown. **Inventory** filters by company, offer, decision and processing state. The Needs more info view accepts operator evidence for identity-resolved technology reviews. Held observations and unresolved identities require evidence resolution before they can enter screening. No automated refresh spends credits.

Each verification request reserves up to three credits per submitted domain. A definitive decline releases the reservation. The request receipt records reported cost when available, otherwise an estimate. Unresolved dispatches keep the reservation. Do not replay them. A worker restart converts interrupted checks into review outcomes. An Apollo search without a stored page blocks further discovery for that run until its receipt is investigated.

The decision and pending sync state commit together. Sync resolves up to 100 accounts, groups additions by target and removals by obsolete memberships, and requires readback. Recovery runs independently for pending or due work. Confirmed membership discrepancies are repaired in batches of up to 100 older accounts per scheduled run. **Apollo sync → company → Reconcile Apollo membership** queues a versioned check without starting discovery. Unrelated lists are preserved. Automatic failures back off and stop after five attempts. Authentication failures and identity conflicts require intervention.

Before upgrading, stop the screening worker, back up PostgreSQL, run migrations and rebuild the frontend. Resume only after web and worker use the same schema. Historical batches and decisions are retained. Do not reverse the additive migrations on a populated database without preserving new history.

## Verify locally

Run `.venv/bin/python manage.py test gtm.saas --noinput` against PostgreSQL. The provider transport tests intercept requests before network I/O. The worker tests use reserved `.example` domains, a database-backed Apollo simulator and scripted TheirStack responses.
