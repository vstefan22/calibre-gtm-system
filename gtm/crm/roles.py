from django.db.models.functions import Lower, Trim

ROLE_OPTIONS = (
    "CEO", "Owner", "Founder", "CFO", "COO", "Head of Operations", "Head of Finance",
    "Director", "Managing Director", "President", "Vice President", "Other",
)
ROLE_ALIASES = {
    **{role.lower(): role for role in ROLE_OPTIONS},
    "chief executive officer": "CEO",
    "chief financial officer": "CFO",
    "chief operating officer": "COO",
    "vp": "Vice President",
}


def role_option(value):
    return ROLE_ALIASES.get(value.strip().lower(), "")


def filter_role(prospects, value):
    if not value:
        return prospects
    key = value.strip().lower()
    prospects = prospects.alias(normalized_role=Lower(Trim("buyer_role")))
    if key == "other":
        return prospects.exclude(normalized_role__in=[alias for alias, role in ROLE_ALIASES.items() if role != "Other"])
    option = ROLE_ALIASES.get(key)
    matches = [alias for alias, label in ROLE_ALIASES.items() if label == option] if option else [key]
    return prospects.filter(normalized_role__in=matches)
