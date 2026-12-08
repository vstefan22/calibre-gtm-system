from .schema import ACTIVITY, DEALS, MAIN, METRICS, SCHEMAS, TESTS


def snapshot(company, contact, *, key="five-tab-synthetic-v1"):
    """Read-only export shaped like the five documented Sheet tabs."""
    second_name = "Unresolved Archive"
    data = {
        MAIN: [
            {
                "Company": company.name, "Prospect Status": "New", "Next Action": "Reach Out",
                "Next Action Date": "12/07/2026", "Date Added": "12/04/2026", "Campaign": "Campaign A",
                "Website": f"https://{company.domain}", "Contact Name": contact.name, "Email": contact.email,
                "LinkedIn": "https://www.linkedin.com/in/calibre-synthetic-chief",
                "LinkedIn Status": "Not Sent", "Buyer Role": "Operations", "Country": "US",
                "Personalization": "Uses an example booking workflow.", "Employee Count": "120",
                "Estimated Annual Spend": "$60,000", "Current Software": "Synthetic Booking",
                "Spend Evidence": "Synthetic observation", "Buyer Time Zone": "America/New_York",
            },
            {"Company": second_name, "Prospect Status": "Engaged", "Buyer Role": "Finance", "Country": "UK"},
        ],
        TESTS: [{
            "Experiment ID": "COPY-HISTORY", "Campaign / Eligible Accounts": "Manual Campaign A cohort",
            "Hypothesis / Variable": "Short opening versus detailed opening", "Variant A": "Short", "Variant B": "Detailed",
            "Primary Metric": "Positive reply", "Enrollment Start": "11/01/2026", "Enrollment Stop": "11/20/2026",
            "Outcome Window (Days)": "14", "Mature Accounts A": "4", "Mature Accounts B": "3",
            "Primary Outcomes A": "1", "Primary Outcomes B": "0", "Primary Rate A": "25%", "Primary Rate B": "0%",
            "Status": "Finished", "Decision / Learning": "Historical manual results retained.",
        }],
        ACTIVITY: [{
            "Date": "12/04/2026", "Company": company.name, "Contact Name": contact.name,
            "Company ID": str(company.pk), "Contact ID": str(contact.pk), "Buyer Role": "Operations",
            "Outreach Channel": "LinkedIn", "Activity Type": "Outbound Touch", "Campaign": "Campaign A",
            "Activity Detail": "Connection Request (No Note)", "Event ID": "historic-synthetic-link",
            "Buyer Time Zone": "America/New_York", "Notes": "Historical import. Exact time unavailable.",
        }],
        DEALS: [{
            "Company": second_name, "Discovery Date": "11/01/2026", "Qualified Date": "11/03/2026",
            "Opportunity Stage": "Qualified", "Buyer Problem/Why Change": "Review repeated booking errors.",
        }],
        METRICS: [
            {"Section": "M", "Metric": "Stale days", "Display Value": "14"},
            {"Section": "E", "Metric": "Legacy campaign enumeration", "Display Value": "#REF!", "Formula": "=#REF!"},
        ],
    }
    return {
        "workbook": "calibre-synthetic-five-tabs", "snapshot": key,
        "tabs": {
            gid: {"headers": list(schema), "rows": [[entry.get(field, "") for field in schema] for entry in data[gid]]}
            for gid, schema in SCHEMAS.items()
        },
    }
