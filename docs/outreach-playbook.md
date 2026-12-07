# Calibre Outreach Playbook

**7 December 2026 · Operating specification**

Use **Apollo** to send emails, look up contact details, and display tasks. Use **the outreach worker** to source and screen accounts, assign offers, enroll contacts, create tasks, and apply holds. Use **Google Sheets** to inspect the pipeline, audit decisions, and track opportunities.

## 1. Targets and launch configuration

| Measure | Operating target |
|---|---|
| New qualified companies | **10 per offer per workday** across five offers. Count each distinct buying company once. Track qualification, outreach readiness, and confirmed scheduling separately. |
| Email | Start with **four Apollo sequences**. Schedule each ready account whose offer has an approved sequence mapping and available mailbox capacity. |
| Manual outreach | **50 calls and 50 LinkedIn actions per workday** from earlier outreach cohorts. These are execution targets. Every eligible call task is created when due, including when the existing backlog exceeds 50. |
| Markets | Source in the **US, UK, Canada, and Australia**. Review live buyer requests daily alongside proactive sourcing. |
| Data costs | Start with free sources outside Apollo and OpenAI. Use permitted public feeds and avoid relying on paid exports or review coverage unless separately approved. |

**Before activation:** enter the four offer-to-sequence mappings after the Google Docs copy is approved, confirm the prebuilt product scope, verify Apollo plan access, and set mailbox limits and task delays. Keep email enrollment disabled for any offer without an approved mapping. The sourcing target still applies. Track expected volume and actual shortfalls without weakening screening rules.

## 2. Source and screen by offer

Store the original source, exact product or property, operator, date observed, and any conflicting evidence. Normalize domains and reconcile aliases, Apollo account IDs, parent companies, brands, and outreach history before assigning an offer. Merge sites only when they share the same buying organization. Hold uncertain matches.

### Free Fit Check and prebuilt SaaS

| Step | Guide |
|---|---|
| **Source** | Use the saved Apollo company searches and named technology filters. Match the company and canonical domain against BuiltWith or a comparable independent source. An official website can verify identity when a free provider lookup is unavailable. Recent case studies and job posts can corroborate evidence. Neither is required. |
| **Record what was verified** | Store company identity separately from tool detection. If the second source confirms the company only, mark the tool as **Apollo-reported** and use conditional language. If a provider sees a named widget, record the widget as the evidence. Internal adoption, plan, seats, and spend remain separate fields. |
| **Fit Check** | Require a named workflow that could be investigated for custom replacement and identify the person or role responsible for it. Record a company-specific spend indicator with its source, such as a documented paid plan, paid seat count or contract value. Confirm removable spend, dependencies, and renewal timing in discovery. |
| **Prebuilt shortlist** | Require evidence that identifies the target SaaS product by name for the company. Check company identity and HQ in the four sourcing markets. Use the campaign to measure buying interest before building. An account can qualify for both offers. Apply the assignment rule in §4. |

BuiltWith’s free API reports technology categories and counts. Check named-technology coverage and lookup allowances before making a provider part of the production verification process. [BuiltWith Free API](https://api.builtwith.com/free-api) · [BuiltWith Domain API](https://api.builtwith.com/domain-api) · [Wappalyzer plans](https://www.wappalyzer.com/pricing/)

### Adobe Commerce migration

Import the Adobe Commerce customer export and release batches after deduplication. Recheck the live storefront, confirm evidence for Adobe Commerce, and match the store to its operator. Keep confirmed stores in the list. Tag multiple storefronts or regions, B2B workflows, subscriptions, integrations, and bespoke checkout to guide scoping and delivery assessment.

Store version, edition details and Cloud status as unknown when unverified. Only use version- or Cloud-specific claims in outreach when the evidence supports them. Requests to move **to** Adobe Commerce go through §3.

### Drupal 7 migration

**A supplied list is optional. Every candidate goes through the same filter.** Collect seeds from any list you provide, permitted public Drupal 7 indexes, broad Apollo Drupal results, and association or trade directories. Verify the final production host or subsite after redirects.

| Outreach gate | Pass condition |
|---|---|
| **Live version** | A direct Drupal 7 marker or current owner documentation identifies Drupal 7 on the exact live property. Generic, historical or conflicting signals go to review. Proactive outreach targets version 7 only. |
| **Site type** | Exclude personal sites and truly minimal properties, such as a placeholder or a page with only a name and contact details. A content-rich informational business or organization site can qualify. Hold unresolved identity or site-type evidence for review. |
| **Formal bids** | Send active formal bids to §3. |

Migration complexity, the number of scope drivers, urgency and estimated project value do not affect Drupal 7 eligibility. [Drupal 7 generator documentation](https://api.drupal.org/api/drupal/includes%21common.inc/function/_drupal_default_html_head/7.x) · [BuiltWith Drupal 7 index](https://trends.builtwith.com/websitelist/Drupal-7)

### Software Rescue

Build a reusable catalog of products and resolve each to its publisher. Store app ID or product domain, review platform or territory, what evidence is accessible, and when to check again. Use the publisher’s headquarters for geography.

| Product source | How to use it |
|---|---|
| **iOS and Android** | Rotate through categories and storefronts using Apple’s public search and AppBrain’s free browse/search allowance. Include consumer and business products. Deduplicate store IDs and refresh promising products first. |
| **Web SaaS, primary lane** | Build a product catalog from permitted feeds and directories. Use SubmitMySaas and Wikidata as supplementary seeds. Verify the live product and operator. Attach product-specific support, incident, community, and review sources. Exclude the Shopify app ecosystem. |
| **Web SaaS, secondary lane** | In Apollo **Companies**, set company HQ to the four markets and save separate **Company keywords → Include any** searches by category, such as appointment scheduling, invoicing, or inventory software. Check each result’s official site for a real product. Use this lane to find publishers missing from the catalog. Apollo’s technology filter targets users of a tool and belongs in the replacement campaigns. |

Search for dated evidence about the exact product. Use Google or Trustpilot review evidence where usable, plus product communities and public support or incident histories. Use sources that permit the collection method. Trustpilot and Capterra restrict automated extraction without permission. [Apple Search API](https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/) · [AppBrain](https://www.appbrain.com/docs/api/pricing) · [SubmitMySaas](https://submitmysaas.com/data) · [Wikidata](https://www.wikidata.org/wiki/Wikidata:Data_access/en) · [Trustpilot terms](https://corporate.trustpilot.com/legal/for-reviewers/terms-of-use-for-consumers/oct-2026) · [Capterra terms](https://www.capterra.nl/legal/terms-of-use)

| Evidence rule | How to apply it |
|---|---|
| **Bug classification** | Require a concrete product failure and affected workflow. A review can contain both a support complaint and a bug. Count the review once, even if it describes several failures or is syndicated. Different failures can contribute to the same product’s evidence. |
| **Review-led screen** | Require an aggregate rating **≤3.7** and bugs in **≥30% of low-rated written reviews** in a defined window. **≥40%** is stronger. Use **1–3 stars** as the pilot definition. Save the numerator and denominator separately from total ratings. For selected excerpts or incomplete collections, label coverage as sample-only and leave the full-window percentage unknown. |
| **Current instability** | Proposed pilot rule is one concrete failure reported in the last **90 days**. A positive review can establish this signal. |
| **Persistent instability** | Proposed pilot rule is a pass on the review-led screen and reports on more than one date in the last **12 months**, with at least one in the last **six months**. No minimum gap, third report, or match on the same defect is required. |
| **Disposition** | Both signals passing gives priority. One signal can go into a lower-priority evidence queue, with severe recent workflow failures and explicit buyer requests reviewed first. Drop old-only evidence from active sourcing. Fix announcements do not change the result. Evaluate later user reports when they appear. |

Before release, identify the affected core workflow and what users could not do, record commercial evidence tied to the product such as paid plans, paying customers or a paid contract, and identify a potential buyer such as the founder or product lead. If active-user count, team size or engineering capacity become hard filters, require actual evidence for each. Download counts and missing Apollo titles leave those facts unknown.

## 3. Monitor live buyer requests

Track rescue or stabilization, legacy modernization, version upgrades, SaaS purchase or renewal, and migration from Shopify or Magento Open Source **to** Adobe Commerce.

| Market | Collection guide |
|---|---|
| **US** | [SAM.gov](https://open.gsa.gov/api/get-opportunities-public-api/), [NASPO state directory](https://www.naspo.org/states/), and [OpenGov](https://opengov.com/products/procurement/for-vendors/). Register all 50 state sources and connect free alerts or feeds in stages. Start with known routes such as New York, Washington and California. |
| **UK** | [Find a Tender and Contracts Finder feeds](https://www.gov.uk/government/publications/open-contracting), then regional portals such as Sell2Wales. |
| **Canada** | [CanadaBuys new and open notices](https://open.canada.ca/data/dataset/6abd20d4-7a1c-4b38-baa2-9525d0bb2fd2), then provincial and institutional sources. |
| **Australia** | [AusTender alerts](https://sellingtogov.finance.gov.au/faq/using-austender), buy NSW and Tenders Victoria. Route notices to an intake mailbox. |
| **Private and nonprofit** | In all four markets, monitor buyer-owned procurement pages, universities, associations, nonprofit sites, public community requests, and [Google Alerts](https://support.google.com/websearch/answer/4815696/create-an-alert). |

Record buyer, original notice, scope and direction, publication date, deadline, status, eligibility, and required channel. Deduplicate by buyer and solicitation ID or canonical URL. Recheck amendments and status before acting. Research extensions and subsequent awards before treating a historical award as renewal evidence. Use the stated submission route for formal bids or explicit buyer requests. Keep formal bids out of generic cold sequences.

## 4. Assign the offer and build the buyer roster

1. **Keep one opening offer per buying company.** Preserve previous assignments from CRM and Apollo history. Choose the offer with the clearest verified reason to reach out when multiple non-experiment offers apply. Hold ambiguous cases.
2. **Split dual-qualified SaaS accounts 50/50.** Randomize eligible Fit Check and Prebuilt overlaps in pairs. Assign one to each offer in the same transaction. Carry an odd account forward. Single-offer accounts stay outside the split. Persist the assignment before enrollment and preserve it across imports, shortfalls, and re-engagement.
3. **Select three distinct current people.** Include an owner, founder or CEO, plus two relevant stakeholders. Usually start with the actual workflow owner. A founder may come first for a small Rescue publisher. If fewer than three roles are verified, record **qualified / roster incomplete** and hold automatic first enrollment under the proposed readiness rule.
4. **Verify roles and get contact details.** Current employer evidence from a clear Google result is sufficient. Prefer an explicit current LinkedIn role where available. Save the source and date. Check for contradictory or stale results and replace departed people. Use **Apollo only** for email and phone data. Use the verified domain to search Apollo or import accounts and use Find People.

| Offer | Usual first buyer | Additional roles |
|---|---|---|
| Free Fit Check | Workflow or tool owner | Finance or Operations and the required executive |
| Prebuilt | Lead accountable for the target workflow | Technical or Operations owner of a switch and the required executive |
| Adobe Commerce | Ecommerce or Digital Commerce lead | Technical commerce lead or COO and the required executive |
| Drupal 7 | Web, Digital, Marketing or Membership owner | IT or program owner and the required executive |
| Rescue | Founder or affected Product lead | Product, Engineering or Operations counterparts, including the executive if they are not first |

[Apollo filters](https://knowledge.apollo.io/hc/en-us/articles/4412665755661-Use-Search-Filters-to-Find-Prospects) · [Apollo account import](https://knowledge.apollo.io/hc/en-us/articles/4409154067981-Import-a-CSV-of-Accounts) · [Apollo People Search](https://docs.apollo.io/reference/people-api-search)

## 5. Run outreach, tasks and re-engagement

| Workflow | Operating guide |
|---|---|
| **Email** | Apollo sends the four approved email-only sequences. Keep one active cold sequence per company. The worker enrolls buyer one against the saved mapping and records prior activity, mailbox availability and confirmed enrollment. Apply country and channel eligibility and suppression at scheduling. |
| **Calls** | **Use standalone Apollo tasks.** Once Apollo records Email 1 as sent and the configured delay passes, the worker creates a task for each due action if the company has verified US HQ, the contact has a usable Apollo phone, and there is no reply, hold or suppression. Assign a suitable local calling window. Task creation ignores queue size. If 63 calls are due, create 63 tasks and carry unfinished work forward. Non-US and unknown-HQ accounts generate zero call tasks. |
| **LinkedIn** | Create a standalone task for each eligible due action with a verified profile, the reason for contact and supporting link. Execute manually. As a starting default, avoid placing two manual channels on the same company on the same day. |
| **Next buyer** | On silence, advance two business days after the previous cadence finishes with confirmed sends. Recheck role and eligibility. A referral or hard bounce with no useful alternate channel can accelerate handoff. Snooze out-of-office replies. A substantive reply or live conversation pauses cold outreach. Apply opt-outs and company-wide rejection at the appropriate scope and cancel affected queued work. |
| **Re-engagement** | Re-screen the same executive **three calendar months after their last actual outbound touch**, or on their requested follow-up date. Recheck role, offer fit, current reason to reach out, and channel eligibility. Release only when the company has no active outreach, conversation or hold. Keep the assigned offer, preserve suppression and count this as re-engagement. |

**Apollo setup:** omit native Call steps from the shared sequences and disable any unnecessary call-generating rules on those sequences. Apollo creates native tasks when contacts reach a manual step, and that step can hold subsequent email. The worker triggers standalone tasks from actual sent-email activity, so no change to Apollo’s native sequence behavior is required. Reconcile any pre-existing call tasks when switching. Enable Apollo’s same-account email reply protection and use a worker-level hold for cross-channel outcomes. [Apollo task behavior](https://knowledge.apollo.io/hc/en-us/articles/28705458602125-Tasks-Overview) · [Sent-email lookup](https://docs.apollo.io/reference/search-for-outreach-emails) · [Create Task](https://docs.apollo.io/reference/create-a-task) · [Skip Task](https://docs.apollo.io/reference/skip-a-task) · [Sequence rulesets](https://knowledge.apollo.io/hc/en-us/articles/4409396858509-Manage-Sequence-Rulesets)

**Email capacity:** reserve scheduled follow-ups before enrolling new contacts. At 50 new companies per workday and three email steps, the steady-state ceiling is up to **150 daily sends** for one buyer per company or **450** for three. At 40 total sends per mailbox, that is **4 or 12 mailboxes** respectively before headroom. These are planning ceilings. Actual launch volume depends on the four mappings, available mailboxes and account outcomes. Forecast US call inventory separately from total sourcing volume.

## 6. Daily operation and audit

Schedule collection daily. Reconcile recent email, replies, manual outcomes, and holds before writing new activity to Apollo. Continue processing healthy sources when another source fails. Give each enrollment and planned task a stable operation ID. After a timeout, look up the Apollo result before retrying. Reuse an overdue task record across days and count a later planned attempt separately.

| System or view | What belongs there |
|---|---|
| **Worker database** | Stable company, contact and product IDs, assignment locks, evidence, operation IDs, and Apollo sync state. |
| **Accounts / Main CRM** | Company readiness, assigned offer, buyer order and verification, channel eligibility, sequence status, next step and hold. |
| **Buying Signals / Intent & Bids** | Product or property evidence and dated requests with eligibility, submission route, deadline and status. |
| **Find Another Contact** | Next buyer and eligible date, handoff reason, and returning executives due for re-screening. |
| **Screening Log** | Append a record for **every pass, rejection, needs-review result, conflict, and re-screen** before an account advances. Include company and property or product IDs, source, timestamp, offer checked, rule version, each check’s result and evidence, final reason, and new or returning status. Link each ready row to its screening record. |
| **Activity Log / Apollo Webhook Log** | Enrollment and task IDs, sent and reply events, attempt and outcome timestamps, sync errors, and retries. |
| **Opportunities** | Scoped need, stage, next action, proposal value, contracted value and cash collected. |

Use the [Google Sheets CRM](https://docs.google.com/spreadsheets/d/1oqZRGjR12Q9HYQF7wrNhJTWpOG30FYHlQg7Tr1r9T0I/edit) to show **qualified → ready → scheduled** by offer, the dual-qualified 50/50 split, re-engagements, work completed, open task backlog, and live bid deadlines. Include the reason for any shortfall and the last successful run per source. You work the queues, log call and LinkedIn outcomes the same day, respond to replies and review bids. Sample both screening passes and rejects, then compare qualified conversations and scoped opportunities per founder hour.

## 7. Build and verify before sending

| Order | Acceptance check |
|---|---|
| **1. Identity and audit** | A duplicate import, company alias, or re-screen cannot change an assigned offer. Fit Check and Prebuilt pairs balance. Every disposition is traceable to a versioned screening record. |
| **2. Existing feeds and execution** | Verify Apollo API access, task permissions, and status readback. Preview contact imports and confirm the four approved mappings on controlled records. A US task becomes due even with 50+ calls open. A UK account receives zero call tasks and continues its email sequence. An uncertain write cannot duplicate a task. |
| **3. Drupal and buyer requests** | Pilot about 100 Drupal properties. Confirm that personal and truly minimal sites fail, content-rich informational sites pass when Drupal 7 is verified, and qualifying live subsites survive. Check duplicate and amended notices and their routing. |
| **4. Rescue discovery** | Compare roughly 100 unique Web SaaS products per discovery lane, with mobile measured separately. Log products with usable dated evidence, ICP passes, matched buying companies and verified rosters. At 5% end-to-end yield, ten ready companies require 200 fresh candidates a day. At 2%, they require 500. Measure free-source yield before depending on it. |
| **5. Re-engagement and launch** | Verify replies and holds stop cold outreach, opt-outs survive re-screening, and a returning executive keeps their assignment. Preview the full pipeline, then release small batches and raise volume as data and mailbox capacity allow. |

**Status:** operating design. The updated Google Docs copy and four Apollo mappings are pending. Lead yield, mailbox capacity and account-specific integrations require live validation. OpenAI API billing is separate from the ChatGPT subscription. [OpenAI billing documentation](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform)
