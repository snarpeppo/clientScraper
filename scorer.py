"""
clientScraper — Lead scoring & segmentation engine.

Uses the Product Strategist's LPS (Lead Priority Score) algorithm to
rank leads and classify them into actionable segments.
"""

import re
from dataclasses import dataclass
from typing import Optional

from scraper import BusinessLead


# ── Segment Definitions ─────────────────────────────────────────────────────

SEGMENTS = {
    "A": {
        "name": "Ghost — No Website",
        "priority": 6,
        "description": "No website at all. Urgent need.",
    },
    "B": {
        "name": "Facebook-Only — Social Substitute",
        "priority": 1,
        "description": "Uses Facebook/Instagram as website. Algorithm-dependent.",
    },
    "C": {
        "name": "Time Capsule — Outdated Site",
        "priority": 2,
        "description": "Has a site but it's clearly old (pre-2022 feel).",
    },
    "D": {
        "name": "Mobile Wreck — Not Mobile-Friendly",
        "priority": 3,
        "description": "Site fails mobile usability. 60%+ traffic is mobile.",
    },
    "E": {
        "name": "Slow Death — Poor Performance",
        "priority": 8,
        "description": "Slow load times. Losing conversions every second.",
    },
    "F": {
        "name": "SEO Ghost — Not Ranking",
        "priority": 9,
        "description": "Not visible in local search results.",
    },
    "G": {
        "name": "No CTA — Brochure Site",
        "priority": 7,
        "description": "Site exists but doesn't capture leads.",
    },
    "H": {
        "name": "Feature Gap — Missing Critical Features",
        "priority": 4,
        "description": "Missing online booking/ordering/key industry feature.",
    },
    "I": {
        "name": "No HTTPS — Security Risk",
        "priority": 5,
        "description": "No SSL. Chrome marks as 'Not Secure'.",
    },
}


# ── Scoring Algorithm ───────────────────────────────────────────────────────

def compute_lead_score(lead: BusinessLead) -> int:
    """
    Lead Priority Score (LPS) algorithm.
    
    Factors (weights based on Product Strategist analysis):
      - Website status: up to 55 pts
      - Social proof (reviews, rating): up to 20 pts
      - Ad spend signal: up to 15 pts
      - Urgency multipliers
    """
    score = 0

    # ── Website Status (0–55 pts) ──────────────────────────────────────
    if not lead.has_website:
        score += 30
    elif lead.website_is_facebook or lead.website_is_instagram:
        score += 25       # Facebook/Instagram only = almost as urgent
    # If they have a real site, we can't tell quality from here
    # (would need mobile/speed checks in a later version)

    # ── Social Proof (0–20 pts) ────────────────────────────────────────
    # More reviews + higher rating = more established, more to lose
    review_points = min(lead.reviews / 50 * 10, 10)  # up to 10 pts at 500+ reviews
    score += int(review_points)

    if lead.rating >= 4.5:
        score += 10
    elif lead.rating >= 4.0:
        score += 7
    elif lead.rating >= 3.5:
        score += 3

    # ── Category-based urgency boost ────────────────────────────────────
    urgency_boost = _category_urgency(lead.category)
    score += urgency_boost

    # ── No-phone penalty (can't reach them easily) ─────────────────────
    if not lead.phone:
        score -= 20

    return max(score, 0)


def _category_urgency(category: str) -> int:
    """Certain industries have higher urgency (trades > services > prof)."""
    cat = category.lower().strip()

    # Tier 1: Trades — highest urgency
    high_urgency = [
        "plumbers", "electricians", "hvac", "roofers",
        "cleaning services", "landscapers", "general contractors",
        "pest control", "tree service", "septic",
    ]
    # Tier 2: Personal services
    med_urgency = [
        "restaurants", "hair salons", "auto repair", "pet grooming",
        "massage therapy", "spa", "nail salon", "barber",
        "food trucks", "caterers", "gyms", "fitness",
    ]
    # Tier 3: Professional services
    low_urgency = [
        "dentists", "lawyers", "accountants", "insurance agents",
        "real estate", "realtors", "doctors", "medical",
    ]

    if cat in high_urgency:
        return 10
    elif cat in med_urgency:
        return 5
    elif cat in low_urgency:
        return 3
    return 5  # default middle


# ── Segmentation ────────────────────────────────────────────────────────────

def classify_segment(lead: BusinessLead) -> str:
    """
    Classify a lead into one of the 9 segments (A–I).
    Returns the segment letter.
    """
    if not lead.has_website:
        return "A"  # Ghost — No Website

    if lead.website_is_facebook or lead.website_is_instagram:
        return "B"  # Facebook-Only

    # For leads WITH a real website, we classify based on what we can infer.
    # In a future version, we'd run mobile/speed/SSL checks.
    # For now, default to 'H' (Feature Gap) as the catch-all for "has a site."
    return "H"


def get_segment_label(segment_letter: str) -> str:
    """Get human-readable segment label."""
    seg = SEGMENTS.get(segment_letter, {})
    return seg.get("name", f"Unknown ({segment_letter})")


def get_segment_priority(segment_letter: str) -> int:
    """Lower number = higher outreach priority."""
    seg = SEGMENTS.get(segment_letter, {})
    return seg.get("priority", 99)


# ── Batch Processing ────────────────────────────────────────────────────────

def process_leads(leads: list[BusinessLead]) -> list[BusinessLead]:
    """
    Score and classify a list of leads in-place.
    Returns the same list sorted by score descending.
    """
    for lead in leads:
        lead.segment = classify_segment(lead)
        lead.lead_score = compute_lead_score(lead)

    # Sort by score descending, then by segment priority
    leads.sort(
        key=lambda l: (
            -l.lead_score,
            get_segment_priority(l.segment),
        )
    )
    return leads
