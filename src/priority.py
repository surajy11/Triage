"""Urgency rules and the priority score (0-100) for the Bitext dataset.
Bitext has no urgency column, so urgency comes from this rule table that WE wrote.
State this clearly in the report: it is a design choice, not ground truth."""
import re

CATEGORY_URGENCY = {
    "payment": "high",        # money problems
    "refund": "high",
    "cancel": "medium",
    "delivery": "medium",
    "shipping": "medium",
    "order": "medium",
    "invoice": "medium",
    "subscription": "medium",
    "account": "medium",
    "contact": "low",
    "feedback": "low",
}
BASE_SCORE = {"low": 25, "medium": 50, "high": 75}
URGENT_WORDS = {
    "urgent", "fraud", "scam", "stolen", "unauthorised", "unauthorized", "deducted", "deduct",
    "blocked", "asap", "immediately",
    "turant", "jaldi", "dhokha",          # Hinglish: immediately, quickly, cheating
}


def derive_urgency(category) -> str:
    return CATEGORY_URGENCY.get(str(category).lower(), "medium")


def priority_score(urgency, text) -> int:
    """Base score from urgency + 10 per urgent word found (max +25), capped at 100."""
    words = set(re.findall(r"[a-z]+", str(text).lower()))
    bonus = min(25, 10 * len(words & URGENT_WORDS))
    return min(100, BASE_SCORE.get(str(urgency).lower(), 50) + bonus)