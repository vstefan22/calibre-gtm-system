# Apollo Company Search list discrepancy

23 December 2026 · Fit Check batch `c95e5a44-d15d-40a2-a8a2-b279f785a548`

Apollo returned four accounts with the Qualified list ID in their own
`label_ids`, yet Company Search treated those four as outside the list in
both inclusion and exclusion searches. This reproduces the discrepancy
directly against Apollo, independently of Calibre's screening logic.

## Limits of the original Company Search test

The operator reported 16 companies in the Apollo Qualified UI. This matches
the count from the pinned inclusion search. The identities in the UI were
not independently compared. Calibre marked 20 companies confirmed, so the
intended 20-company list was not verified. Treat the four mismatches as
unresolved syncs for operational purposes.

The first ten API tests used Company Search. None queried the saved Accounts list
directly. A returned label ID alone cannot establish effective list membership.
For the ten December 22 candidates the local database has no per-company
sync observations. The 51 legacy sync request records from that day do not
identify operations or outcomes. The evidence cannot distinguish a write that
never took effect from a later membership change or stale search data.

## Evidence

The original page was saved at 12:22:47 UTC. Its six exclusions included
`6b27dd9b2919990010ed69cd` (Calibre · Qualified). Replaying the saved
filters at 13:18:18 UTC returned the same 100 organization IDs, including
the same four saved accounts.

| Account | Apollo account created on 22 Dec (UTC) | Qualified label returned | Found by inclusion | Returned despite exclusion |
|---|---|---|---|---|
| The Leading Hotels of the World | 15:10:52 | Yes | No | Yes |
| Versapay | 15:11:01 | Yes | No | Yes |
| Audi of America | 15:11:08 | Yes | No | Yes |
| Orca Security | 15:11:17 | Yes | No | Yes |

The four returned account IDs and domains matched Calibre's saved records.
The six other Qualified accounts created in the same 25-second window
filtered correctly. All ten were API-created accounts. A simple age cutoff
does not explain the split. Calibre's shared sync timestamp predates some
account creation times, so it cannot establish the exact time of label addition.

## Controlled comparisons

All tests used POST /api/v1/mixed_companies/search, page 1, up to 100
results. Tests 2–6 pinned the four affected accounts and eight controls from
the original page. Tests 7–10 pinned 33 distinct organization IDs drawn from
20 Qualified, nine Needs more info and four controls. The unfiltered response
confirmed those membership counts. These were targeted samples and cannot
estimate a workspace-wide error rate.

| Test | Filter | Returned | Apollo request ID |
|---|---|---:|---|
| 1 | Original Fit Check, six exclusions | 100 of 1,076 | `6b5b8447-4de8-4a89-9520-db5b903bf4d9` |
| 2 | 12, no exclusion | 12 | `be9af81d-732f-44d7-86d6-8c4b107c3fc9` |
| 3 | 12, six exclusions | 12 | `e414d97c-9764-4e3f-b22c-8d81babf9421` |
| 4 | 12, exclude Qualified alone | 12 | `bfa3fed4-291a-43af-b452-c95395264679` |
| 5 | 12, six exclusions with Qualified first | 12 | `80931782-502d-4208-8d73-4d484b490610` |
| 6 | 12, six exclusions and all parameters in JSON | 12 | `1df904bc-635f-4532-9830-5befe1f22ece` |
| 7 | 33, no list filter | 33 | `d906f121-3327-4ba2-abdc-f0e82c2ec9cf` |
| 8 | 33, six exclusions | 8 | `aea03e4c-df0a-4786-a1d9-ab67db0ed466` |
| 9 | 33, exclude Qualified alone | 17 | `c2fa80e7-6446-49b1-84df-99fff9320421` |
| 10 | 33, include Qualified alone | 16 | `971b9bde-7294-4fc2-a417-4b42685b8695` |

For tests 7–10 the same organization_ids[] were sent as query parameters.
Test 7 used an empty JSON object. Test 8 sent the original six IDs in
`not_account_label_ids`. Tests 9 and 10 sent the same single Qualified ID
in `not_account_label_ids` and `account_label_ids`, respectively.

Test 8 removed all nine Needs more info accounts and 16 Qualified accounts.
Test 9 removed the same 16 Qualified accounts. Test 10 returned precisely
those 16. All four controls survived both exclusions and none passed inclusion.
This isolates a discrepancy between Apollo's search membership and the
labels it returns. Only Apollo can confirm whether the underlying cause
is a stale index, a membership mapping issue or another internal mechanism.

## Follow-up for Apollo support

Compare requests 7–10 at 13:18:56–13:19:22 UTC on 23 December. Why does
Company Search omit these four accounts when including their returned
label ID and retain them when excluding it? Please compare the membership
used by search with each account's returned labels and confirm whether
these filter parameters are supported on this endpoint.

All ten searches returned HTTP 200. [Apollo Company Search](https://docs.apollo.io/reference/organization-search)
lists one credit per page. Ten pages imply ten credits. No response
included X-Credits-Charged. No writes, outreach, or support submission
were performed against Apollo.


## Follow-up using saved accounts

At 13:30 UTC, POST /accounts/search with only the Qualified list ID returned
16 saved accounts. All 16 matched by account ID. A union of the three managed
lists returned 25 accounts, including nine Needs more info. Both omitted the
same four Qualified companies. Individual GET /accounts/{id} responses for
those four each returned the expected account ID, organization ID and
Qualified label. These were separate requests from the paid Company Search tests.

| Read | Apollo request ID |
|---|---|
| Qualified saved accounts | `8fab942f-3012-4048-bc0b-2bb6365b4c71` |
| All three managed lists together | `40e34b5c-c183-452f-8b5b-51ccea5116ac` |
| Versapay account | `3fbdbeac-e42f-4b33-9055-2131b495b613` |
| Audi of America account | `2e1c8be2-2474-4385-bc32-f20c9098c241` |
| Orca Security account | `7b6d11f5-343f-4f95-983e-8ff30503f9c4` |
| The Leading Hotels of the World account | `fde13104-b06e-4da0-8761-7b68e453d10c` |

### Why Calibre showed success

In revision `c72ee23`, `sync_candidate` used `memberships` after adding the
label. That function returned immediately when the individual account had
a label array. It only searched the list if that array was absent. All four
individual responses would pass this test today. The worker also passed the
same start time to each company. Migration 0005 classified every non-null
`synced_at` as confirmed without performing a new membership check.
The later batch implementation still had individual-account shortcuts,
including for small retries. The legacy logs cannot prove what Apollo
returned immediately after each write or why its two views diverged.

### Verification with the revised reader

At 13:31 UTC the new code checked all 29 local confirmations against each
managed list separately. Three read-only HTTP 200 responses yielded
the following exact account-ID matches.

| List | Returned | Request ID |
|---|---:|---|
| Qualified | 16 | `3e3c280c-c79c-48a9-9439-de7265111091` |
| Needs more info | 9 | `064b661c-2166-4ca2-8368-e01a5ae71089` |
| Rejected | 0 | `ae1ff8eb-6cdf-4043-8f56-86517b342ba5` |

Local audit batch `efd51241-1e4b-454d-b1e1-f3029b9a78af` preserved the
four prior timestamps and recorded the missing memberships as blocked.
No live repair was attempted. The individual responses still show the label,
so a repeated addition may be a no-op. Escalate the conflicting request IDs
to Apollo if the list remains inconsistent. Avoid removing working labels
to force a refresh.

Apollo documents [saved account search](https://docs.apollo.io/reference/search-for-accounts)
and [individual account reads](https://docs.apollo.io/reference/view-an-account)
at zero credits. These nine responses omitted a charge header. No paid
discovery, enrichment or external writes occurred in this follow-up.
