# Calibre GTM operator setup

Use the work database `calibre_gtm_work` and the existing Django origin `http://127.0.0.1:8000`. Keep demo data in the preview database. The web process and each worker must use the same PostgreSQL connection and relevant provider settings.

## 1. Complete the Apollo and TheirStack configuration

A private, Git-ignored `.env` was prepared in this checkout. It uses `calibre-gtm-work` as the local Apollo scope label. Keep that label stable when operating against the same Apollo workspace. Simulation is the default and the schedule is off.

1. In Apollo's developer settings, create or locate a key that can search companies and read and write saved accounts and lists. Enter it as `CALIBRE_SAAS_APOLLO_KEY` in the local file. [Apollo authentication](https://docs.apollo.io/reference/authentication)
2. Copy the exact technology identifiers for **Salesforce Sales Cloud** and **Monday.com** into the two Apollo UID settings. Use the technology catalog linked from the Company Search documentation. [Apollo Company Search](https://docs.apollo.io/reference/organization-search)
3. For scheduled screening, set `CALIBRE_SAAS_APOLLO_DAILY_PAGES` to the positive number of Apollo search pages both offers share per day. **Run screening now** bypasses this limit and leaves the scheduled allowance intact. Add at least one authorized TheirStack key and leave unused slots blank. A missing or zero per-account budget uses TheirStack's account limits without an additional Calibre cap. The worker skips empty slots. A rate limit or credit rejection stops screening until manual resume, when the next available account may be used. [TheirStack credit model](https://theirstack.com/en/docs/api-reference/credits-and-metering)
4. Apply any pending SaaS migration before using the current intake controls. You can work in the existing CRM while deferring that migration.
5. Set `CALIBRE_SAAS_MODE=live` when the credentials and budgets are ready. Restart the Django process on port 8000 and start `.venv/bin/python manage.py runworker --saas --loop` in a separate terminal. Both commands load the SaaS settings from the local `.env` automatically. Each SaaS loop cycle starts a fresh process. A failed batch stops the run until manual resume. Explicit shell variables override the file.

## 2. Source the five offers

### Free Fit Check and Prebuilt

1. In **Operations → Company screening**, choose **Run screening now**. The first real run spends your configured search and screening credits. Keep the schedule off for this run.
2. Free Fit Check runs first. Apollo searches the US, UK, Canada and Australia for companies with 51–500 total employees, at least 50 people in Sales and Salesforce Sales Cloud. TheirStack confirms Salesforce. Prebuilt uses the same four countries, 300–1,000 employees and Monday.com, with TheirStack confirmation.
3. Both searches send the current Apollo company-list IDs directly as exclusions. Calibre also checks its own company history. Keep unscreened companies out of company lists if you want the worker to consider them. Review **Main CRM**, **Screening results**, and **Excluded companies**. Apollo sync manages **Calibre · Qualified**, **Calibre · Rejected**, and **Calibre · Needs more info**.
4. Check the Sales department filter against a sample from your Apollo saved search. The request was tested offline. Its live behavior and real qualification volume still need confirmation. A manual run requires 10 newly qualified companies per offer for completion and reports shortfalls. After a completed run you can qualify another manual batch on the same date. **Cancel screening** stops further requests and preserves fetched company data in **Apollo candidates**.
5. Set `CALIBRE_SAAS_SCHEDULE=1` and restart Django and the worker when you want scheduled runs at **10:00 CET weekdays**, fixed UTC+1.

### Adobe Commerce migration

1. Start with a customer or technology export containing company names and storefront URLs. Your existing export is the input for this offer.
2. Open the final live storefront and identify the actual operating company. Save the observed URL, date and evidence that distinguishes **Adobe Commerce** from **Magento Open Source**. Hold Magento-family matches with an unresolved edition.
3. Record scoping signals such as multiple storefronts, B2B, custom checkout or subscriptions. Enter verified companies in **CRM → Main CRM → New lead** and assign **Adobe Commerce migration**, or use the CRM import flow for a batch. Add the verification evidence and next action to the lead.
4. Keep buyer requests to migrate *to* Adobe Commerce in a separate follow-up queue. This offer currently uses operator verification and CRM entry. The daily Apollo worker does not source it.

### Drupal 7 migration

1. Build a candidate list from your own domains, permitted Drupal 7 directories, broad Apollo Drupal results, or trade and association sites.
2. Resolve redirects to the exact production site or subsite. Verify Drupal 7 through a current direct marker or current operator documentation. Check that the site belongs to an identifiable business or organization and contains substantive content. Leave generic Drupal matches, personal sites and minimal placeholders out of the qualified batch.
3. Record the final URL, version evidence, operator and date. Add or import verified leads into **Main CRM** under **Drupal 7 migration**. Route formal bids through the buyer's published process. This offer currently uses operator verification and CRM entry. [Offer qualification rules](outreach-playbook.md#2-source-and-screen-by-offer)

### Software Rescue

1. For real discovery, provision authorized Brave and Tavily credentials and load `CALIBRE_RESCUE_DISCOVERY=live`, `CALIBRE_RESCUE_BRAVE_KEY` and `CALIBRE_RESCUE_TAVILY_KEY` in the server and Rescue worker environments. The documented setup calls for free-only settings with overages off.
2. Run `.venv/bin/python manage.py rescue_sources --benchmark` once you intend to run the 50-search-per-provider benchmark. Measure distinct products, fully qualified companies and searches per qualification. For daily discovery, run `.venv/bin/python manage.py runworker --rescue --loop`. Brave is primary and Tavily is fallback. SubmitMySaaS and the historical mobile datasets are supplemental sources.
3. Open **Screening → Software Rescue**. Open the original evidence, verify a live commercial product with real users, check that the publisher is independent and small, and verify the current founder, CTO or product lead. Unknown exact headcount can pass when there is evidence of a small founder-led company.
4. For **Recurring problem**, find two independent reports of the same failure in 90 days, with one in the last 30 days. If the vendor claims a fix, verify its release date and find a report after it. Use **Import verified evidence**. A passing decision creates or links a CRM company. **Historical instability** remains disabled until a reliable automated source supplies six months of coverage. It then requires at least ten negative written reviews and technical complaints in at least half. [Rescue commands and evidence format](../README.md#software-rescue-preview)

## 3. Work the CRM and outreach queues

1. For a manual batch, use **Main CRM → Import preview → Apollo CSV staging → Dry run**. Review identity matches and conflicts, then choose **Apply snapshot**. The standard worker processes queued imports. Use `.venv/bin/python manage.py runworker --loop` for that worker.
2. In **Main CRM**, assign the offer, verify buyer identity and role, add notes, and set the next action and due date. For the managed pilot, build a roster of three distinct, currently verified people including an executive. Respect holds and suppression. Log replies and outcomes in **Activity Log**, convert qualified opportunities through **Log or convert**, update deal fields in **Opportunities**, and review recorded activity and revenue in [Revenue Intelligence](revenue-intelligence.md).
3. In **CRM → Offers**, edit the dialer opener. Use **CRM → Tests/Experiments** to set the hypothesis, A/B copy or openers, dates and primary metric when supported. Assign it to the related offer and inspect the recorded exposure and outcomes. Copy tracked in a test needs a matching recorded touch to count.
4. In **Today**, work the due queue, record outcomes, and use **Next prospect → Dial** when a call is eligible. The fixed 50-call work target is separate from the task-based quota. The new company intake creates CRM companies and Apollo list memberships. The repo's managed outbound worker still uses a simulator. Real Apollo sends, contact enrollment, call tasks and outreach activity require a separately commissioned workflow. [Apollo tenant validation](apollo-tenant-validation.md)

## 4. Set up Dialer, LinkedIn, Blog and Networking

| Feature | Setup and daily use |
|---|---|
| **Dialer** | Try the opener, outcome and next-prospect flow in simulation first. For controlled calling, configure a Twilio project, voice app, caller ID, API credentials, a dedicated test number, and stable HTTPS callbacks. Use controlled mode on the allowlisted number and verify audio, callback replay and task readback before separately activating live dialing. The current app gates recording through its configured policy and recording controls. [Dialer settings and commissioning](../README.md#controlled-provider-commissioning) |
| **LinkedIn outreach** | Use verified buyer profile links and handle actual outreach in LinkedIn. Log the touch or reply in the CRM and update the next action. Calibre's task preview and LinkedIn Content editor are separate workflows. |
| **LinkedIn Content** | Open **LinkedIn Content → ChatGPT subscription** and authorize your own ChatGPT account. Confirm usage settings and enable this surface. Run `.venv/bin/python manage.py runworker --editorial --loop`. Choose **Current week** or **Upcoming week**, add voice samples and approved evidence, request a draft, review and approve it, then publish or schedule in LinkedIn and record the confirmation. [LinkedIn editorial setup](linkedin-content.md#chatgpt-subscription-setup) |
| **Blog** | Keep `CALIBRE_BLOG_PROVIDER=openai_chatgpt`. Open **Blog → ChatGPT subscription** and opt in for Blog separately. Run `.venv/bin/python manage.py runworker --blog --loop`. Create an offer-linked brief, add sources and authorized assets, draft, clear claims and approve. Configure the production host and destinations in Blog settings, prepare production Markdown, publish it in your CMS, record the live URL and update measurements. This path uses your ChatGPT subscription without an OpenAI API key. [Blog subscription and publishing notes](implementation-progress.md#blog-through-a-chatgpt-subscription) |
| **Networking** | In **Networking → Preferences**, set in-person locations and travel dates, then add the Netherlands, Bosnia and Herzegovina, Serbia and Croatia to **Online markets**, one per line. Review saved events and source links. The live discovery adapter uses its own metered OpenAI API setup. If you enable it, use `.venv/bin/python manage.py runworker --networking --loop` with the configured limits. [Networking configuration](../README.md#networking-preview) |

The workers run alongside Django and use port 8000 through the existing web app. They need to remain running for their queued and scheduled jobs to execute.
