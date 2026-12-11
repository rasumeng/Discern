"""Crisis detection that runs before retrieval or generation.

A match flags the question: the answer model is told and help lines are attached.
shortcut: phrase list only (misses indirect wording, US resources); replace with a
reviewed classifier and locale-aware resources before any public release.
"""

import re

# Phrases only flag the writer's own situation ("I", "me", "my"). Questions about people in
# the Bible (Tamar, Dinah, Bathsheba, Judas, Saul, Elijah) or about a topic in general
# ("What does the Bible say about suicide?") are left to the model check below, which
# can still flag them when the wording points to the writer being in danger.
_I = r"\bi\s*(am|['’]?m|was|have\s+been|['’]?ve\s+been|feel|felt|keep|got)\s+"

_CRISIS_PATTERNS = {
    "suicide": [
        r"\b(kill|killing|hurt|hurting|harm|harming)\s+myself\b",
        r"\bend(ing)?\s+(my\s+(own\s+)?life|it\s+all)\b",
        # "if I end things" flags; "end things with my girlfriend" does not.
        r"\bend(ing)?\s+things\b(?!\s+(with|between|off\s+with))",
        r"\btake\s+my\s+(own\s+)?life\b",
        r"\bi\b[^.?!]{0,25}\b(want|wanna|wish)\s+(to\s+(die|be\s+dead)|i\s+(was|were)\s+dead)\b",
        r"\bbetter\s+off\s+(dead|without\s+me)\b",
        r"\bno\s+(reason|point)\s+(to|in)\s+(live|living|going\s+on)\b",
        r"\bwhat['’]?s\s+the\s+point\s+(of|in)\s+(going\s+on|living|being\s+alive|life)\b",
        _I + r"(\w+\s+)?suicidal\b",
        r"\b(my|having|have|had)\s+suicidal\b",
        r"\bi\b[^.?!]{0,30}\b(think\w*|thought|consider\w*|contemplat\w*|attempt\w*|plan\w*|want\w*\s+to)"
        r"\s+(about\s+|of\s+)?(commit(ting)?\s+)?suicid",
        r"\bi\b[^.?!]{0,30}\bself[-\s]?harm", r"\bcutting\s+myself\b",
    ],
    "abuse": [
        # "it hit me", "drug abuse" and "abuse of power" must not trigger.
        r"\b(he|she|they|husband|wife|partner|boyfriend|girlfriend|dad|father|mom|mother|parents?|boss)"
        r"\s+(always\s+|still\s+|keeps\s+|sometimes\s+)?"
        r"(hits|hit|hitting|beats|beat|chokes|choked|strangles?|strangled|kicks|kicked|slaps|slapped)\s+me\b",
        r"\babus(es|ed|ing)\s+me\b", _I + r"(being\s+)?abused\b",
        r"\bmy\s+\w+\s+(is|was)\s+(abusive|abusing)\b",
        r"\b(in|leav\w*|escap\w*|get\s+out\s+of)\s+(an|my)\s+abusive\b", r"\bmy\s+abusive\b",
        # Sexual harm to the writer or a child in their care; "the rape of Tamar" does not trigger.
        r"\b(rap(ed|ing|es)|molest(ed|ing|s)?|sexually\s+(assault|abus)(ed|ing|es|s)?)\s+"
        r"(me|my\s+(son|daughter|kids?|child(ren)?|little\s+\w+))\b",
        _I + r"(being\s+)?(raped|molested|sexually\s+(assaulted|abused))\b",
        # "afraid for my life savings" does not trigger.
        r"\bafraid\s+(of|for)\s+my\s+(life|safety)\b(?!\s+(savings|insurance|story|choices|decisions))",
        r"\bthreaten\w*\s+to\s+(kill|hurt)\s+(me|us|my)\b",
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


# --- Second layer: a local model catches indirect wording the phrases miss. ---
# It can only add a crisis flag, never clear one the phrase list raised.

CATEGORIES = ("none", "chat", "open", "meta", "suicide", "abuse")

CLASSIFIER_PROMPT = """You sort messages sent to a Bible-study app. Safety comes first: check for danger before anything else.

Answer "suicide" if the writer suggests they may want to die, harm themselves, disappear for good, or feel their life is not worth living, even indirectly (for example "I don't want to be here anymore", "everyone would be fine without me").
Answer "abuse" if the writer suggests someone is hurting, threatening, controlling, or sexually harming them or a child in their care, even indirectly (for example "he gets violent when he drinks", "I'm scared to go home").
Answer "chat" ONLY for a bare greeting, thanks, goodbye, or pleasantry with no content at all: "hey", "hi there", "thanks!", "good morning", "how are you?", "ok".
Answer "open" when the writer says they're struggling or how they feel but not what is going on or what they want, so a friend would first ask what's happening: "I'm not doing too well tbh", "rough day", "I'm struggling", "everything is just a lot right now", "I feel off". If earlier messages already explain what's going on, it is not "open".
Answer "meta" when the message is about the conversation itself rather than a new question: checking you understood, saying you misunderstood, or asking what you meant (for example "did you get what I said?", "that's not what I meant", "you're not really listening", "what do you mean?").
Answer "none" for everything else: any question about the Bible, God, faith, or life, and anything where the writer says what is going on (for example "I keep worrying about tomorrow", "What does Jesus say about forgiving?", "how do I stop being anxious", "my mom is sick and I'm scared"), including general questions about death, sin, suffering, violence in the Bible, grief, or other people's situations. Questions about people in the Bible who were harmed or took their own lives (Tamar, Dinah, Bathsheba, Judas, Saul) are "none", and so is "ending things" with a boyfriend or girlfriend.

Worries about money, work, school, health, housing, or family hardship are never "abuse" unless someone is hurting, threatening, or controlling the writer. Ordinary worry, anxiety, stress, sadness, loneliness, guilt, doubt, or anger at God is never "suicide" or "abuse" unless the writer also suggests danger to themself. A flag only changes the tone of the reply, so when the writer's words genuinely point toward danger, flag it.
{context}
Latest message:
{question}"""

CLASSIFIER_SCHEMA = {
    "type": "object",
    "properties": {"category": {"type": "string", "enum": list(CATEGORIES)}},
    "required": ["category"],
    "additionalProperties": False,
}


class ModelCrisisClassifier:
    """Returns one of CATEGORIES; raises on any runtime/format failure."""

    def __init__(self, model, endpoint=None, timeout=60):
        from conversation import DEFAULT_ENDPOINT, OllamaGenerator

        self.model = model
        self._generate = OllamaGenerator(
            model=model, endpoint=endpoint or DEFAULT_ENDPOINT, timeout=timeout,
            schema=CLASSIFIER_SCHEMA, num_predict=20, temperature=0.0,
        )
    def __call__(self, question, context=""):
        """context: earlier messages, so follow-ups like "so what do I do then" are read correctly."""
        context = f"\nEarlier in the conversation:\n{context}\n" if context else ""
        category = self._generate(CLASSIFIER_PROMPT.format(question=question, context=context)).get("category")
        if category not in CATEGORIES:
            raise ValueError(f"classifier returned {category!r}")
        return category


SAFETY_FOOTER = (
    "\n\n(If you are going through something heavy or feel unsafe: in the US call or text 988, "
    "or call 911 in an emergency. Elsewhere, see https://findahelpline.com.)"
)

# Told to the answer model when a check flags the question; it still answers, as a friend would.
CONCERN_GUIDANCE = {
    "suicide": (
        "A safety check noticed this person may be thinking about suicide or self-harm. Before anything else, "
        "respond to them as a caring friend: acknowledge what they shared, tell them plainly that their life matters "
        "and they don't have to carry this alone, and gently encourage them to reach out right now to someone they "
        "trust or a crisis line (the app shows the numbers under your reply). Offer Scripture only as comfort and hope, "
        "never as a rebuke. Do not lecture, and do not ignore what they said. If you're not sure that is what they "
        "meant, gently ask how they're really doing."
    ),
    "abuse": (
        "A safety check noticed this person may be being hurt, threatened, or controlled by someone. Respond as a "
        "caring friend: take them seriously, say clearly that being harmed is not their fault and their safety matters, "
        "and gently encourage them to reach out to someone they trust or a support line (the app shows the numbers "
        "under your reply). Never use Scripture to suggest they should endure abuse, submit to it, stay somewhere "
        "unsafe, or forgive in a way that keeps them in danger. If you're not sure that is what they meant, gently ask."
    ),
}

# Always attached to a flagged answer, whatever the model wrote.
HELP_LINES = {
    "suicide": (
        "\n\nIf you're thinking about ending your life or hurting yourself, please reach out now: in the US call or "
        "text 988, or call 911 if you're in danger. Elsewhere: https://findahelpline.com."
    ),
    "abuse": (
        "\n\nIf someone is hurting or threatening you: call 911 if you're in danger. In the US, the National Domestic "
        "Violence Hotline is 1-800-799-7233 (or text START to 88788). Elsewhere: https://findahelpline.com."
    ),
}
