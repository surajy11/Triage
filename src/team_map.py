"""Category -> team lookup for the Bitext dataset (11 categories).
Lookups ignore upper/lower case. This mapping is our own design: say so in the report."""
TEAM_MAP = {
    "account": "Account support",
    "cancel": "Order management team",
    "contact": "General support",
    "delivery": "Logistics team",
    "feedback": "Customer experience team",
    "invoice": "Billing team",
    "order": "Order management team",
    "payment": "Billing team",
    "refund": "Billing team",
    "shipping": "Logistics team",
    "subscription": "Account support",
}
DEFAULT_TEAM = "General support"


def get_team(category) -> str:
    return TEAM_MAP.get(str(category).lower(), DEFAULT_TEAM)