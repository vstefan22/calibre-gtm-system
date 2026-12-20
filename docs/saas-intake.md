# Apollo company screening

**Operations → Company screening → Run screening now** queues the full workflow. It searches both offers, verifies technology, saves qualified CRM companies and reconciles the three Apollo status lists. The same queue handles the weekday schedule. It targets ten qualified Free Fit Check companies and then ten distinct Prebuilt companies per CET date.

Apply the schema with `.venv/bin/python manage.py migrate`, rebuild the frontend with `npm --prefix frontend run build`, and keep this worker running alongside Django:

```sh
.venv/bin/python manage.py runworker --saas --loop
```

The default mode uses only database-backed synthetic Apollo and TheirStack data. The tests create their own fixtures in a separate PostgreSQL database. The regular preview starts with no SaaS fixture companies.

## Production configuration

Configure secrets only in the worker and web process environment. Both processes must use the same mode, database and Apollo tenant. Set these values before asking the production worker to run:

| Environment variable | Value |
|---|---|
| `CALIBRE_SAAS_MODE` | `live` to use Apollo and TheirStack. The default is `simulation`. |
| `CALIBRE_SAAS_APOLLO_KEY` | Apollo credential scoped for Company Search and saved account and list reads and writes. |
| `CALIBRE_SAAS_APOLLO_TENANT` | Stable identifier for the authorized Apollo workspace. |
| `CALIBRE_SAAS_APOLLO_SALESFORCE_UID`, `CALIBRE_SAAS_APOLLO_MONDAY_UID` | Exact Apollo technology IDs for Salesforce Sales Cloud and Monday.com. |
| `CALIBRE_SAAS_APOLLO_DAILY_PAGES` | Approved daily Company Search page allowance shared by both offers. |
| `CALIBRE_SAAS_THEIRSTACK_KEY_1` through `CALIBRE_SAAS_THEIRSTACK_KEY_4` | Four distinct authorized TheirStack credentials in failover order. |
| `CALIBRE_SAAS_THEIRSTACK_CREDITS_1` through `CALIBRE_SAAS_THEIRSTACK_CREDITS_4` | Approved per-account monthly credit budgets. |
| `CALIBRE_SAAS_SCHEDULE` | Set to `1` for weekdays at 10:00 CET, fixed UTC+1. Leave unset for manual runs. |

Run the first production intake manually, then enable the schedule. The button starts company searches, credit-bearing technology checks and company list updates. It creates no messages, enrollments or outreach tasks. Search and list synchronization use the Apollo REST API. The Sales department filter and account-specific provider responses have only been verified offline.

Calibre manages **Calibre · Qualified**, **Calibre · Rejected** and **Calibre · Needs more info**. It reads all other Apollo lists for exclusions, including any historical Seen list that still exists in the workspace. Screening and exclusion results stay outside the CRM.

## Verify locally

Run `.venv/bin/python manage.py test gtm.saas --noinput` against PostgreSQL. The provider transport tests intercept requests before network I/O. The worker tests use reserved `.example` domains, a database-backed Apollo simulator and scripted TheirStack responses.
