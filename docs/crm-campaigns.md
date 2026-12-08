# CRM campaign and experiment catalog

1. Backfill campaigns and experiment references from existing CRM data, preserving historical names and statuses. Check the migration on a fresh PostgreSQL database and the local preview.
2. Use catalog relationships for lead assignment, activity attribution, opportunities, experiment eligibility and Metrics. Verify that only active campaigns can receive new assignments and that historical filters remain usable.
3. Add the Campaigns table and shared catalog dropdowns. Verify the count links, status changes and campaign filters in the preview.

Campaign status governs campaign selection in CRM. Historical imports preserve recorded campaign names and can add a catalog entry in preparation. Tests without an imported definition stay identifiable as historical references. Campaign changes do not rewrite historical attribution or change GTM provider settings.

## Operator behavior

- Create and change campaign status in **CRM → Campaigns**. Campaign names are stable. New leads, opportunity attribution, Apollo CSV staging and newly linked experiments use active campaigns from the same dropdown catalog.
- Campaign and experiment filters include historical values so pausing or completing a campaign keeps prior work visible. An unassigned record stays unassigned until an operator selects a campaign. An observed reply to an existing simulated email retains the campaign and test attached to the original send.
- **Tests/Experiments** defines tests and the campaigns where they can be used. The existing company-level assignment selects a single eligible running test and retains the frozen arm. A campaign change can end the lead's current attribution while preserving the previous test's assignment and audit history.
- **Active companies** counts distinct companies with a New, Active Outreach or Engaged lead in the campaign. **Replies** counts recorded Reply and Reply Received events. **Open Opportunities** counts attributed opportunities with a stage outside Closed Won and Closed Lost. The counts link to the corresponding filtered records.
- Existing campaign labels were backfilled as **In preparation** because the prior data did not store campaign status. Historical test references without a definition can be completed in Tests/Experiments. Historical imports can optionally supply explicit Eligible Campaigns on test rows, or Campaign and Test on opportunity rows. The original workbook headers remain supported.

## Verified

The local migration preserved the values on two prospects, three activity records and one opportunity, and linked the existing campaign name. The API tests cover count and filter agreement, campaign eligibility, preserved historical references and late-reply attribution. Safari verified all four status options and the campaign-filtered Main CRM view. Live Apollo remains disabled.
