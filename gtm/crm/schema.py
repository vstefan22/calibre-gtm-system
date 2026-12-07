"""Exact observed source headings. Keep unknown display values in ImportRow.raw."""

MAIN, METRICS, TESTS, ACTIVITY, DEALS = "0", "1453509856", "954511021", "844084653", "993995537"


def fields(text):
    return dict(line.split("=", 1) for line in text.strip().splitlines())


SCHEMAS = {
    MAIN: fields("""
Company=company_label
Prospect Status=status
Next Action Date=next_action_date
Next Action=next_action
Contact Name=contact_name
LinkedIn=linkedin
LinkedIn Status=linkedin_status
Personalization=personalization
Buyer Role=buyer_role
Email=email
Website=website
Campaign=campaign
Positioning=positioning
Industry=industry
Employee Count=employee_count
Country=country
Estimated Annual Spend=annual_spend
Phone=phone
Current Software=software
ICP Fit=icp_fit
Spend Evidence=spend_evidence
Disqualification Reason=disqualification_reason
Date Added=date_added
Test=test
Test Group=test_group
Notes=notes
Buyer Time Zone=buyer_zone
"""),
    METRICS: fields("""
Section=section
Metric=metric
Display Value=display_value
Formula=formula
"""),
    TESTS: fields("""
Experiment ID=code
Campaign / Eligible Accounts=eligibility_text
Hypothesis / Variable=hypothesis
Variant A=variant_a
Variant B=variant_b
Primary Metric=primary_metric
Enrollment Start=enrollment_start
Enrollment Stop=enrollment_stop
Outcome Window (Days)=window_days
Checkpoint / Decision Rules=checkpoint
Mature Accounts A=mature_a
Mature Accounts B=mature_b
Primary Outcomes A=outcomes_a
Primary Outcomes B=outcomes_b
Primary Rate A=rate_a
Primary Rate B=rate_b
Downstream Check=downstream
Status=status
Decision / Learning=decision
Notes=notes
"""),
    ACTIVITY: fields("""
Date=date
Company=company_label
Contact Name=contact_name
Buyer Role=buyer_role
Outreach Channel=channel
Activity Type=kind
Response Type=response
Campaign=campaign
Test=test
Notes=notes
Outreach Timestamp=occurred_at
Buyer Time Zone=buyer_zone
Buyer Local Send Time=buyer_local_time
Local Time Bucket=time_bucket
Test Group=test_group
Activity Detail=detail
Message Variant=variant
Message Text=message_text
Company ID=company_ref
Contact ID=contact_ref
Outreach Round ID=round_ref
Email Step=email_step
Event ID=event_ref
"""),
    DEALS: fields("""
Company=company_label
Discovery Date=discovery_date
Champion=champion
Economic Buyer=economic_buyer
Current Annual Spend=current_spend
Avoidable Annual Spend=avoidable_spend
Replacement Feasibility=feasibility
Renewal Date=renewal_date
Users=users
Key Integrations=integrations
Buyer Problem/Why Change=problem
Pain Notes=pain
Qualified Date=qualified_date
Fit Check Offered Date=fit_offered_date
Fit Check Accepted Date=fit_accepted_date
Fit Check Completed Date=fit_completed_date
Assessment Offered Date=assessment_offered_date
Assessment Sold Date=assessment_sold_date
Proposed Project Value=proposed_value
Contracted Revenue=contracted_revenue
Alternative Chosen=alternative
Proposal Sent Date=proposal_date
Decision Date=decision_date
Opportunity Stage=stage
Lost Reason=lost_reason
Cash Collected=cash_collected
Decision Risk Notes=risk_notes
"""),
}

DATE_FIELDS = {
    "date", "date_added", "next_action_date", "enrollment_start", "enrollment_stop", "discovery_date",
    "renewal_date", "qualified_date", "fit_offered_date", "fit_accepted_date", "fit_completed_date",
    "assessment_offered_date", "assessment_sold_date", "proposal_date", "decision_date",
}
MONEY_FIELDS = {"annual_spend", "current_spend", "avoidable_spend", "proposed_value", "contracted_revenue", "cash_collected"}
NUMBER_FIELDS = {"employee_count", "users", "window_days"}
MANUAL_FIELDS = {"mature_a", "mature_b", "outcomes_a", "outcomes_b", "rate_a", "rate_b"}
