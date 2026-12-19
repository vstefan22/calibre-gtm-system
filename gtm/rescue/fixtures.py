from datetime import timedelta


def evidence(day):
    website = "https://rescue-studio.example"
    facts = {
        "publisher": {"name": "Rescue Studio", "domain": "rescue-studio.example", "country": "US",
                      "independent": True, "employees": None, "small_founder_led": "Founder and three teammates.",
                      "source": website + "/team", "evidence": "Synthetic company profile."},
        "buyer": {"name": "Example Founder", "role": "Founder", "source": website + "/team",
                  "evidence": "Synthetic company profile."},
        "active": {"source": website + "/community", "evidence": "Current customers discuss their use."},
        "commercial": {"source": website + "/customer", "evidence": "Synthetic paid customer case study.",
                       "kind": "paying_customers"},
        "shopify": False,
    }
    reports = [{
        "source": "fixture-forum", "external_id": str(index), "author": f"fixture-customer-{index}",
        "url": f"https://support.rescue-studio.example/thread/{index}", "published": day - timedelta(days=age),
        "kind": "issue", "technical": True, "excerpt": excerpt, "failure": "sync drops records",
        "consequence": "Customers cannot reconcile their invoices.",
    } for index, age, excerpt in ((1, 7, "Sync drops invoices from this month's register."),
                                  (2, 60, "After syncing, several invoices vanished from my register."))]
    return facts, reports
