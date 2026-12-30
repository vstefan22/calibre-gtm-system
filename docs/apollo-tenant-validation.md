# Apollo tenant validation checklist

No live Apollo capabilities have been verified in this repository. Local checks exercise a database simulator. Run the tenant exercise only after a separate authorization for the controlled attempts and the participants. Keep the Calibre preview on the simulator.

## Inputs to collect

- Tenant and subscription, restricted API access and endpoint permissions, rate and credit ceilings, authorized operator and task assignee, and an isolated tenant or isolated sequences and sender.
- Consenting controlled inboxes and managed contacts for US and UK cases, a US test phone, and a controlled LinkedIn profile. Capture a baseline of sequence memberships, messages, tasks and opt-outs.
- Three approved copy drafts and explicit mappings from approved offers to sequence ID, copy version, sender account ID and first step ID when observable. Obtain the founder's prebuilt scope and the decision for any offer without a sequence.
- Approved jurisdiction and channel rules, sender limits and reserved capacity, call and LinkedIn delays, local windows, and escalation owner. Use test-only sender limits and remove native call steps and call-generating rules on the test sequences.
- Authorization for read-only access to the intended mailboxes if Apollo cannot show stable send or reply evidence. Supply mailbox provider, participant scope, and correlation fields.

## Run order and evidence

Record tenant, timestamp, redacted request and response, relevant IDs, endpoint entitlement, rate and credit effects, observed propagation time and pass/fail for each case. Use the contracts in [the technical plan](technical-plan.md#4-apollo-integration-and-execution-contracts).

| Capability | Preview status | Controlled tenant acceptance |
|---|---|---|
| Organization, saved contacts, enrichment and sender | Synthetic verified attributes and assumed contact fields | Compare a bounded organization search and saved-contact preview with the UI. Distinguish search person IDs from saved contact IDs. Verify exact email/employer match, sender access, phone eligibility and credit cost. If separately authorized, create one isolated contact and read it back. |
| Enrollment and timing | Simulated acceptance and separately observable scheduling | Record pre-write memberships. Enroll one controlled saved contact using the approved test sender and sequence. Inspect per-contact success or skip. Read back the uniquely matching new membership and timing. Repeat with an old membership and a rejected contact. Aggregate success and an old membership are insufficient proof. |
| Actual Email 1 and follow-ups | Simulated message step and occurrence time | Observe scheduled versus actual completed send and identify stable step, campaign, sender, contact and enrollment round. Verify the controlled Inbox and Sent Items agree. Check paging and overlap. If missing step identity, validate complete newly enrolled history before using earliest observed actual send. |
| Reply, bounce, out-of-office and opt-out | Revisions to the same simulated message, local holds and durable suppression | Reply on an older message outside the delivery lookback and measure visibility delay. Repeat with substantive, ambiguous, out-of-office, bounce and opt-out cases. Confirm local freshness thresholds and test Apollo account-level reply protection and stop or snooze behavior. Simulate an incomplete feed and verify the affected paths fail closed. |
| Mailbox fallback | No live or simulated mailbox connector | If needed and authorized, exercise read-only Sent Items and inbound replies in the isolated mailboxes. Correlate actual sends and replies to the exact round by message or thread ID. Establish measured coverage. Leave the send-triggered call path gated until reliable. |
| Standalone calls and LinkedIn tasks | Simulated create, lookup, skip and complete | Create controlled tasks with unique markers, assignee, saved contact ID, type, due timestamp, and context. Verify a non-US account produces zero call tasks and native sequence call steps do not add duplicates. Read back skip and completion by task ID and distinguish task completion from an observed touch. |
| Uncertain writes and cancellation | Accepted-but-hidden simulated task and enrollment, later readback and compensating stop/skip | Induce a controlled lost response or stop the worker after dispatch. Confirm no second intent on empty search. Introduce a controlled opt-out while the result is unresolved. When the original object becomes visible, reconcile its identity and confirm remote terminal status. |
| Volume, mailbox capacity and reconciliation | Synthetic 63-call test with no queue-size cap | Measure sustainable polling across separate feeds, 429/Retry-After handling, and sender capacity after follow-ups. Compare expected tasks with observed unique remote IDs. Run scale checks on simulator or an explicitly approved controlled setup. |
| Historical activity, handoff and re-entry | Simulated ordered handoff and calendar re-screen | Review existing managed membership and opt-out import. Validate cadence-completed evidence, referral or bounce handoff, role changes and no duplicate enrollment. Confirm person, email and company permissions survive reimport and changes to Apollo IDs. |

Record each live capability as **Verified**, **Blocked** or **Unavailable** after the exercise. Attach the sanitized payload fixture, timing measurements and next action for any gap. Close controlled enrollments and skip outstanding controlled tasks. Keep the approved sequence mappings and live ramp gated pending this evidence.

Public-source yield, the Drupal property pilot, formal buyer feeds, Rescue review coverage, Google Sheets mirroring and launch capacity are follow-on rollout milestones.
