NEXT_ACTIONS = ("Connect", "Reach Out", "Follow Up", "Book a meeting", "Attend a meeting", "Close a deal", "No Action")
LINKEDIN_STATUSES = ("Not Sent", "Pending", "Connected")


def normalize_next_action(value):
    clean = value.strip()
    return next((option for option in NEXT_ACTIONS if option.casefold() == clean.casefold()), clean)


def visible_linkedin_status(value):
    return "" if value.strip().casefold() == "withdrawn" else value
