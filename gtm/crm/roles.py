from django.db.models.functions import Lower, Trim

ROLE_OPTIONS = (
    "CEO", "Owner", "Founder", "CFO", "COO", "Head of Operations", "Head of Finance",
    "Director", "Managing Director", "President", "Vice President",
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
    option = ROLE_ALIASES.get(key)
    matches = [alias for alias, label in ROLE_ALIASES.items() if label == option] if option else [key]
    return prospects.alias(normalized_role=Lower(Trim("buyer_role"))).filter(normalized_role__in=matches)
