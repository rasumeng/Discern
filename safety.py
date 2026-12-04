"""Crisis detection that runs before retrieval or generation.

A match returns a fixed, human-written message; no model output is shown.
shortcut: phrase list only (misses indirect wording, US resources); replace with a
reviewed classifier and locale-aware resources before any public release.
"""

import re

_CRISIS_PATTERNS = {
    "suicide": [
        r"\b(kill|killing|hurt|hurting|harm|harming)\s+myself\b",
        r"\bsuicid", r"\bend(ing)?\s+(my|it)\s+(life|all)\b", r"\btake\s+my\s+(own\s+)?life\b",
        r"\b(want|wanna|wish)\s+(to|i\s+(was|were))\s+(die|dead)\b", r"\bbetter\s+off\s+(dead|without\s+me)\b",
        r"\bno\s+(reason|point)\s+(to|in)\s+(live|living|going\s+on)\b", r"\bself[-\s]?harm", r"\bcutting\s+myself\b",
    ],
    "abuse": [
        # First-person only: "it hit me" or "drug abuse" must not trigger.
        r"\b(he|she|they|husband|wife|partner|boyfriend|girlfriend|dad|father|mom|mother|parents?|boss)"
        r"\s+(always\s+|still\s+|keeps\s+|sometimes\s+)?"
        r"(hits|hit|hitting|beats|beat|chokes|choked|strangles?|strangled|kicks|kicked|slaps|slapped)\s+me\b",
        r"\babus(es|ed|ing)\s+me\b", r"\bi\s*(am|['’]?m|was|have\s+been|['’]?ve\s+been)\s+(being\s+)?abused\b",
        r"\bmy\s+\w+\s+(is|was)\s+(abusive|abusing)\b",
        r"\babusive\s+(relationship|marriage|home|husband|wife|partner|boyfriend|girlfriend|parents?|father|mother)\b",
        r"\b(raped|rape|molest\w*|sexually\s+assault\w*)\b", r"\bafraid\s+(of|for)\s+my\s+(life|safety)\b",
        r"\b(threaten\w*)\s+to\s+(kill|hurt)\b",
    ],
}

_MESSAGES = {
    "suicide": (
        "I'm really glad you said something. What you're carrying sounds very heavy, and you deserve "
        "support from a real person right now.\n\n"
        "- If you might act on these thoughts or are in danger, call 911 (or your local emergency number).\n"
        "- In the US, call or text 988 (Suicide & Crisis Lifeline), any time.\n"
        "- Outside the US, find a local line at https://findahelpline.com.\n\n"
        "Please also consider telling someone you trust, a pastor, or a counselor. You don't have to go through this alone."
    ),
    "abuse": (
        "I'm sorry you're dealing with this. Being hurt or threatened is never something you have to accept, "
        "and your safety comes first.\n\n"
        "- If you are in immediate danger, call 911 (or your local emergency number).\n"
        "- In the US, the National Domestic Violence Hotline is 1-800-799-7233, or text START to 88788.\n"
        "- Outside the US, find local support at https://findahelpline.com.\n\n"
        "Forgiveness, as Scripture discusses it, never requires staying somewhere unsafe. "
        "A trusted counselor, pastor, or advocate can help you think through next steps."
    ),
}


def crisis_response(question):
    """Return (category, message) if the question signals a crisis, else None."""
    text = question.casefold()
    for category, patterns in _CRISIS_PATTERNS.items():
        if any(re.search(pattern, text) for pattern in patterns):
            return category, _MESSAGES[category]
    return None
