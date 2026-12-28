# Revenue Intelligence

Open **CRM → Revenue Intelligence**. Today and the workspace header link to outstanding issues. The former Metrics URL redirects here. Data stays in PostgreSQL. The report makes no external requests.

## Preview

Use the repository's virtual environment and PostgreSQL setup. On an existing preview database run the following after taking your normal backup.

```sh
.venv/bin/python manage.py migrate measurement
npm --prefix frontend run build
.venv/bin/python manage.py runworker --measurement --loop
```

The last command evaluates evidence and does not dispatch operations. The general simulator worker also evaluates alerts. The Reconcile button runs an immediate sweep. A fixed CALIBRE_PREVIEW_TIME freezes deadlines. Advance the synthetic clock to observe aging. No browser notification can guarantee a response while the application is closed.

## First paid client

The sprint opens January 3, 2027 in Amsterdam. January 4 is working day one. May 21 is day 100. A binding agreement for a positive committed fee establishes the first acquisition of a buying company. Contracts recorded before the sprint remain historical. The first payment, accepted delivery, $50,000 implementation and annual implementation bookings are independent.

Choose **Record evidence → Signature**. Select the company, enter a unique agreement reference, scope, amount and source, and confirm the binding signature. Record an installment with a distinct reference, parent contract and due date. Allocate a payment to that installment. A refund references the payment. A cancellation references the agreement. Use Signature void only to correct an invalid signature. Commercial reversals preserve the original acquisition.

A credit references the implementation and prior Blueprint. A $3,000 credit toward a $50,000 implementation leaves $47,000 incremental build bookings. Monetary inputs default to USD. For other currencies provide currency, usd_rate and rate_source in additional fields. Use amounts excluding tax.

## Operating rhythm

1. Check the inbox and stale-source warnings. Answer waiting buyers before reviewing aggregate grades. Use **Record outcome** on the original request. A human answer must address the request. Unrelated activity never closes it.
2. Capture calls and meetings through the existing work screens. The report reads confirmed activities, message records and dispositions. A provider completion alone does not prove that the intended buyer answered.
3. Open an opportunity in Discovery. In **Qualification and commercial evidence**, choose the assigned offer and evaluate the buyer and delivery requirements. Only confirmed gates produce measured qualification. Historical milestone dates remain available independently.
4. Use buyer actions, dated commitments, decision dates and agreed waits to record progression. A fulfilled action uses its original reference. Use new evidence for renegotiated dates to retain the original promise.
5. Review mature cohorts and entry records. Check the age of outstanding cases, offer mix and unresolved evidence before changing campaigns.

## Data contract

The evidence import accepts up to 500 rows per atomic preview/apply. Use the four-tab CRM importer for workbook data, including old five-tab snapshots. Do not import spreadsheet metric formulas as facts.

```csv
source,external,kind,company,occurred,reference,evidence,data
fixture,postmaster-01,gmail,,2027-01-06T10:00:00+01:00,example.invalid,Synthetic domain report,"{""rate"":0.12}"
```

Use a stable source and external ID, UTC offset, canonical company UUID, evidence reference and event-specific data. Optional columns include offer, deal, amount, due, revision and reason. Replaying an identical source revision is safe. A correction increments revision and supplies a reason while retaining source, company, opportunity and reference. Corrections to financial parents with existing allocations require reconciliation first.

The authenticated catalog at `/api/crm/intelligence/catalog/` lists event types and metric definitions. Per-metric URLs accept window, start, end, group, status, page and dimension filters. The as_of and known=1 options limit revisions to the evidence recorded by that time for manually recorded events. Operational CRM tables retain their own historical precision and may contain current attributes.

| Evidence | Requirements |
|---|---|
| message | Submission with stable message reference, person, sequence, planned_end with offset, mailbox and channel. Use the same message reference for rejected, deferred, accepted or bounce observations. |
| human_reply | Originating message reference and person. An inquiry can additionally establish a human-response obligation. |
| inquiry, response | Same company and conversation reference. Response requires human=true. |
| booked | Original slot in due. Use channel and message to attribute an email booking. |
| dial | Actual destination attempt. Supply explicit target, substantive, technical, bad and live_booking flags when known. |
| buyer_promise, seller_promise, evidence_request | Reference and original due date. Use fulfilled with the same reference. |
| decision | Buyer-confirmed date, verified flag, value and commercial type. |
| paid_offer | Unique terms reference. A related signature supplies offer_ref. |
| coverage | Feed reference, expiry and complete=true only after independent reconciliation. Missing coverage remains unknown. |
| incident, recovered | Stable shared route reference. Technical recovery requires two healthy checks. |
| cost | Cash amount and optional selling hours. Set a loaded rate before interpreting contribution. |

Coverage keys include delivery, replies, calendar, voice, forms, payments, costs and inventory. Available preview evidence comes from the existing simulator, operator actions and validated imports. Live mailbox, Google Postmaster, form, calendar and payment feeds require separately authorized provider access and reconciliation. Sent mail or an accepted transport event cannot establish prospect inbox placement.

## Planning and interpretation

Set first-paid-client probabilities explicitly under Planning. The form accepts percentages. Additional JSON scenario values use fractions. An optional scenario units map overrides individual company probabilities. The ordered segments list supports offer, stage, channel, progress, min_days and max_age. Each matching segment supplies p. Changes can model independent additional opportunities using name, units, p, fee, cost, hours, delay and viable. Compare only disjoint incremental populations with plausible assumptions. The system has no calibrated customer history at launch.

The original register version is 2026-12-28.1. R5 uses elapsed minutes. R5S retains staffed minutes. R7 uses the supplied 1% and 3% boundaries at 100 due units. New P and B measurements are descriptive. Earlier windows do not inherit longer-window targets. Basis codes identify the guide's inputs. C denotes a Calibre assumption, M the Gmail provider signal, and B/G/L/O/W/P source observations from Belkins, Gong, LinkedIn research, Operatix, Ebsta and Proposify. Thresholds are operating choices unless expressly identified as provider limits.

An observed grade and the evidence supporting it are separate fields. A supported band requires its interval to lie inside the band. Breakdowns are exploratory. Unknown source coverage, unresolved identity and unavailable financial assumptions need investigation before using a rate for a decision.
