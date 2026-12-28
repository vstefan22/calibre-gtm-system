# Five-tab CRM implementation

Source of truth is the attached **Calibre CRM rebuild · Five-tab implementation specification for Codex**. Its verified anchors are used below. The source workbook and Apps Script remain read-only. The React shell, Material UI theme, URL filters, TanStack Query, session/CSRF client, Django domain services, and Apollo simulator are in place. There is one root AGENTS.md.

## Build order

1. Register the source field map and provenance models in `gtm/crm`. Implement deterministic historical staging, dry run and apply before adding operator actions.
2. Build the Main CRM, Activity and Opportunities services, DRF routes and screens. Keep outcomes, audit and conversion in the same transaction. Reuse GTM suppression, holds, and work outcomes.
3. Build the separate company-level copy experiment register and Metrics A–P read model. Compare trusted sections with hand-computable fixtures; report missing source artifacts or dimensions.
4. Extend the existing simulator, worker and outbox for operator-approved personalization and incoming tasks/events. Replay the historical import → Today → one actual outcome → opportunity/audit flow.
5. Verify in PostgreSQL and React, build from a clean checkout, and record the verification and live gates.

## Action parity map

| Spec and evidence | Screen/API and service | Acceptance |
|---|---|---|
| §1, five tab gids and exact headers | Main CRM import, `/api/crm/import/`, `crm/importer.py` | `HistoricalImportTests`: dry-run, missing/duplicate headers, invalid dates/formulas, duplicate replay, duplicate legacy events, excluded tab and zero outreach |
| §2, Code.gs initialize/batch, status edits and integrity audit | Main CRM actions and Metrics N, `crm/actions.py` | `CRMActionTests`: fill blanks, preserve typed/manual fields, disqualify, conversion |
| §2, Code.gs Email/touch and phone dispositions | Main CRM and Today, `crm/actions.py` and `gtm/workspace.py` | Friday/calendar and phone variants, one touch plus meeting, explicit callback, DNC suppression |
| §2, Code.gs replies, opt-out and meetings | Main CRM and Activity, `crm/actions.py`, GTM protection | Exact text/channel, hold/clear behavior, actual meeting only |
| §2, LinkedIn actions and opt-in URL logging | Main CRM, `crm/actions.py` | Pending/Connected constraints, exact texts, default off and deliberate operator attestation |
| §2, reviewed AI transfer and integrity | Main CRM preview/apply, `crm/actions.py` | Allowlist, stale/op-key conflict, no AI evidence/touch or unverified contact email |
| §2, Activity Log source schema | Activity, `/api/crm/activity/` | Event provenance, source/time/filter/detail and amendment |
| §3, Code.gs experiment eligibility/assignment and manual numbers | Tests/Experiments, `crm/experiments.py` | Shared company arm, ambiguous policy hold, frozen cohort/window and historical manual data |
| §4, Code.gs conversion and milestone transitions | Opportunities, `crm/actions.py` | Replayed conversion, dates, missing revenue and required lost reason, amendment |
| §6, Apollo mapper | Main CRM, staged Apollo CSV and shared initializer | Malformed/formula/stale rows, missing country, dedupe, no enrollment from import |
| §6, ApolloPersonalizationSync.gs | Main CRM preview/approve, existing outbox/simulator | Exact saved contact binding, failed/delayed writes, selected field and hash |
| §6, ApolloOutboundWebhook.gs and task/reply parity | Existing worker and Today, internal receipt/task state | Correlated event, duplicates, late replies, deletion, uncertainty and one completion |

## Metrics map

The following mapping documents retired workbook reports. See [Revenue Intelligence](revenue-intelligence.md) for the replacement. Tests use Amsterdam time and fixture-derived values. The workbook banner trusted A–C, H and M. The frozen workbook formulas/display export was not supplied, so any fixture agreement is labelled fixture agreement only.

| Section/anchor | Source, calculation and test |
|---|---|
| A, rows 5–10 | Activity, Prospect schedules and Deal dates/values; test messages vs touches, distinct/due |
| B, 13–18 | Event, added and milestone windows; test 7/30 and all-time |
| C, 21–33 | Distinct contacted/replied/positive/booked/held and Deal milestones; test mixed-grain ratios |
| D, 37–54 | Activity/response source labels; test event distinct and response share |
| E, 58–74 | Campaign snapshots and explicit Deal campaign attribution; test denominator and unknown wins |
| F, 58–74 | Message variant vs test arm; test unknown when downstream attribution absent |
| G, 78–91 | Channel snapshots; test reply/company denominator and unavailable qualification attribution |
| H, 78–91 | Role groups and event-time role; test grouped contacts/touches/replies |
| I, 96–131 | Software, size/spend bands, evidence and industry; test Unknown |
| J, 136–148 | Milestones, disqualification and Decimal economics; test positive-payback denominator |
| K, 154–168 | Loss reasons and alternative counts/share |
| L, 154–168 | Date-pair latency with ordering/precision checks |
| M, 174–202 | Due/missing schedule and exact stale milestone fallback; test configured threshold |
| N, 190–230 | Read-only integrity issues with drill-down |
| O, 190–230 | Operator qualitative opportunity facts |
| P, 190–230 | Missing provenance/time, formula gaps and attribution limits |

Decisions pending for live cutover: source export and deployment revision, exact reviewed-AI live handler allowlist, campaign eligibility when free text, downstream/opens attribution, and authenticated Apollo permissions and exact response bodies. Use safe explicit preview defaults while those remain unverified.

## Read-only workbook verification

Verified the four record-tab header ranges and Metrics cells A5:N10, A13:J18, A21:H33, H78:P91, A174:J178 and A184:J193 using the authenticated workbook connector. Section A uses Reply Received and an exact list of message details. B All Time includes undated company, touch and reply rows with a company label, and won rows without a decision date. H uses ordered role matching and non-exclusive company membership for legacy downstream counts. M uses a ten-row workbook display and the specified stale fallback. The app preserves the original type/detail text, reimplements the calculation in Python, and exposes role membership values separately from explicit downstream attribution. The test population is synthetic. A dated, authorized snapshot covering all five tables is still required for count-by-count reconciliation of the live workbook.

## Deliberate behavior differences

- Corroborated historical opt-outs preserve consent state, but import never queues cancellation, outreach, enrollment, or provider operations. Ambiguous consent records enter import review. The existing worker applies suppression on later work.
- LinkedIn first-URL logging starts disabled and requires explicit confirmation that the operator actually sent the request. The app does not infer outreach from a link by itself.
- Historical AI email requires matching saved Apollo evidence. Unsupported AI fields, stale expected values and changed receipts are rejected. The exact live Apps Script allowlist and legacy positional CSV indexes still need cutover verification; the preview uses typed fields and an explicit positional map.
- Closed Lost needs a reason for new actions. Reasonless imported losses remain visible in the integrity audit. Closed Won can retain unknown revenue. Ambiguous historical deal matches require review.
- Historical date-only rows are shown as such. Metrics do not infer missing timestamps, openings, classification, or channel attribution. A legacy company can appear in more than one buyer-role group. Stable GTM IDs take precedence over a coincidentally shared display label.
- Simulated provider completion, deletion or a repeated webhook receipt cannot manufacture an actual touch or its disposition. Duplicate reply observations use a corroborated reply ID where present. Without a stable reply ID, the fixture preserves the first correlated observation and the live reply-identity gate remains open.
