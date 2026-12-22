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

Run the first production intake manually, then enable the schedule. The button starts company searches, credit-bearing technology checks and company list updates. It creates no messages, enrollments or outreach tasks. Search and list synchronization use the Apollo REST API. The Sales department filter and account-specific provider responses have only been verified offline.

Calibre manages three status lists, **Calibre · Qualified**, **Calibre · Rejected** and **Calibre · Needs more info**. It reads the current company-list IDs from Apollo at the start of screening and sends them directly in `not_account_label_ids` in the Company Search JSON body. Discovery does not enumerate list members or require their websites. Previously saved candidates get a company-only membership check before reuse because their list status may have changed since they were fetched. People lists and employer lookup are outside this workflow.

Each TheirStack request covers up to ten companies, bounded by the source offer’s remaining qualification slots. The request expands Salesforce and Monday.com together. A company using both stays with the offer that sourced it. A company detected using just one can qualify for the corresponding offer if the recorded Apollo facts meet its criteria. Calibre reuses the stored signals when switching offers or resuming a run. Operations shows provider requests and reported or estimated credits.

**Operations → Manual company review** shows crossover companies with missing headcount evidence. Check the listed facts before selecting **Qualify** or **Disqualify**. Qualify adds the company to CRM immediately and counts separately from the automated quota. Disqualify records the rejected decision outside the CRM. The review action makes no provider calls. The next intake run syncs the resulting Apollo list update.

## Verify locally

Run `.venv/bin/python manage.py test gtm.saas --noinput` against PostgreSQL. The provider transport tests intercept requests before network I/O. The worker tests use reserved `.example` domains, a database-backed Apollo simulator and scripted TheirStack responses.
