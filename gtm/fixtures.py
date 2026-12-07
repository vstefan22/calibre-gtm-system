from .models import Offer


def fit_pass():
    return dict(named_tool=True, footprint=True, workflow=True, owner=True)


def prebuilt_pass():
    return dict(named_product=True, in_scope=True)


def row(key, country="US", offers=None, roster_size=3):
    domain = f"{key}.example"
    url = f"https://{domain}/company"
    if offers is None:
        offers = {Offer.FIT: fit_pass(), Offer.PREBUILT: dict(named_product=True, in_scope=False)}
    roles = ("Workflow lead", "Operations lead", "Founder")
    return {
        "identity_key": key, "name": key.replace("-", " ").title(), "domain": domain, "url": url,
        "excerpt": "Official synthetic company page identifies the operator and its appointment scheduling workflow.",
        "facts": {
            "identity": {"identity": True}, "country": country, "hq_verified": True,
            "offers": offers, "reentry_reason": "Appointment workflow remains in scope",
        },
        "roster": [
            {
                "person_key": f"{key}-{rank}", "name": f"{first} {key.title()}", "role": roles[rank - 1],
                "rank": rank, "executive": rank == 3, "apollo_id": f"sim-{key}-{rank}",
                "email": f"{first.lower()}@{domain}", "phone": f"+1202555010{rank}" if country == "US" else "",
                "linkedin": f"https://profiles.example/{key}-{rank}",
                "timezone": "America/New_York" if country == "US" else "Europe/London", "source_url": url,
            }
            for rank, first in enumerate(("Alex", "Sam", "Taylor")[:roster_size], 1)
        ],
    }


def demo_rows():
    calls = [row(f"studio-{index:02d}") for index in range(1, 64)]
    uk = row("london-studio", country="GB")  # Even with a phone, the US HQ gate applies.
    uk["roster"][0]["phone"] = "+12025550101"
    both = {Offer.FIT: fit_pass(), Offer.PREBUILT: prebuilt_pass()}
    drupal = dict(live=True, drupal7=True, organization=True, substantial=True)
    drupal_rows = [
        row("community-archive", offers={Offer.DRUPAL: drupal}, roster_size=2),
        row("personal-blog", offers={Offer.DRUPAL: {**drupal, "organization": False}}),
        row("contact-only", offers={Offer.DRUPAL: {**drupal, "substantial": False}}),
    ]
    drupal_rows[0]["url"] = "https://community-archive.example/legacy/archive"
    drupal_rows[0]["excerpt"] = "The live archive subsite declares Drupal 7 and has substantial informational content."
    return calls + [
        uk, row("reply-hold"),
        *(row(f"overlap-{index}", offers=both, roster_size=2) for index in range(1, 4)),
        *drupal_rows,
    ]
