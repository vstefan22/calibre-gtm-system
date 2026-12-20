from django.conf import settings

from gtm.intake import BASICS, RULES
from gtm.models import Offer

RESCUE_CRITERIA = (
    "Independent publisher with at most 50 employees, or credible evidence of a small founder-led company when the exact count is unknown.",
    "Live product outside the Shopify app ecosystem, with real users and evidence of paying customers, paid transactions, or a paid contract.",
    "Verified current founder, CTO, or product lead.",
    "Recurring problem: two independent reports of the same concrete failure within 90 days, including one in the last 30 days. If a fix was claimed, verify the release date and a later report.",
)


def qualification_criteria(offer):
    if not offer:
        return []
    common = list(BASICS.values())
    if offer == Offer.RESCUE:
        historical = ("Historical instability: complete six-month automated review coverage, at least ten distinct written "
                      "1–3-star reviews, and technical failures in at least half.")
        if not settings.RESCUE_HISTORY_SOURCES:
            historical += " This route is currently disabled pending a reliable review source."
        return [*common, *RESCUE_CRITERIA, historical]
    if offer == Offer.FIT:
        return [*common,
                "Apollo identifies Salesforce Sales Cloud, 51–500 employees, and at least 50 employees in Sales.",
                "TheirStack confirms Salesforce use for the same company."]
    if offer == Offer.PREBUILT:
        return [*common, "Apollo identifies Monday.com and 300–1,000 employees.",
                "TheirStack confirms Monday.com use for the same company."]
    return [*common, *RULES[offer].values()]
