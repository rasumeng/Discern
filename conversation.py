"""Small offline-first RAG conversation layer over Discern retrieval.

Generation is delegated to a local Ollama instance only. Citations are
validated against retrieved verse IDs and rendered from the database.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from database import DB_PATH
from retrieval import get_passage_context, search_scripture
from safety import (
    _MESSAGES as CRISIS_MESSAGES,
    CONCERN_GUIDANCE,
    HELP_LINES,
    SAFETY_FOOTER,
    ModelCrisisClassifier,
    crisis_response,
)
from semantic import passage_reference

DEFAULT_MODEL = "qwen2.5:0.5b"
DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
MAX_QUESTION_LENGTH = 1000
MAX_SEARCH_RESULTS = 4
MAX_EVIDENCE = 15
MAX_UNMARKED_CITATIONS = 4
# Said when no passage fits: an invitation to keep talking, not an error.
NO_ANSWER_NUDGE = (
    "I couldn't find a passage that speaks to that directly. "
    "Could you tell me a bit more about what's going on?"
)
# Matches "[E2]" and the forms small models also write: "[E2, E3]" and ranges "[E1-E5]".
_CITATION_MARKER = re.compile(r"\[\s*E\d+(?:\s*[,\-–]\s*E?\d+)*\s*\]")
_RANGE = re.compile(r"E(\d+)\s*[\-–]\s*E?(\d+)")


def _ids_in(marker):
    """IDs in one marker, ranges expanded: "[E1-E3, E7]" -> E1, E2, E3, E7."""
    ids = []
    for part in re.split(r"\s*,\s*", marker.strip("[] ")):
        span = _RANGE.fullmatch(part)
        if span and int(span[1]) <= int(span[2]) <= int(span[1]) + MAX_EVIDENCE:
            ids += [f"E{n}" for n in range(int(span[1]), int(span[2]) + 1)]
        else:
            ids += re.findall(r"E\d+", part)
    return ids


def _marker_ids(text):
    """Evidence IDs cited inline, in order."""
    return [i for marker in _CITATION_MARKER.findall(text) for i in _ids_in(marker)]


def _split_markers(text):
    """Rewrite "[E2, E3]" and "[E2-E3]" as "[E2][E3]" so every client renders one form."""
    return _CITATION_MARKER.sub(lambda m: "".join(f"[{i}]" for i in _ids_in(m.group())), text)


class ConversationError(Exception):
    """Base exception for local conversation failures."""


class ModelUnavailableError(ConversationError):
    """The local model runtime or requested model is unavailable."""


class NoEvidenceError(ConversationError):
    """Retrieval found no Scripture text suitable for an answer."""


class InvalidModelResponseError(ConversationError):
    """The model response is malformed or cites unprovided evidence."""


@dataclass(frozen=True)
class Citation:
    evidence_id: str
    reference: str
    text: str
    translation: str

    def to_dict(self):
        return {
            "evidence_id": self.evidence_id,
            "reference": self.reference,
            "text": self.text,
            "translation": self.translation,
        }


@dataclass(frozen=True)
class ConversationAnswer:
    question: str
    answer: str
    citations: tuple[Citation, ...]
    model: str
    context: tuple[str, ...] = ()  # passages containing the cited verses
    concern: str | None = None  # "suicide" or "abuse" when a safety check flagged the question

    def to_dict(self):
        return {
            "question": self.question,
            "answer": self.answer,
            "citations": [citation.to_dict() for citation in self.citations],
            "model": self.model,
            "context": list(self.context),
            "concern": self.concern,
            "semantic_grounding_verified": False,
            "verification_note": "Citation IDs are validated against retrieved verses; whether each claim is supported is not automatically verified.",
        }


def _validate_endpoint(endpoint):
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Ollama endpoint must use HTTP on localhost; remote endpoints are disabled")
    return endpoint.rstrip("/")


class OllamaGenerator:
    """Minimal stdlib-only client for a local Ollama chat endpoint."""

    ANSWER_SCHEMA = {
        "type": "object",
        "properties": {
            # Written first: small models misread far less when they restate the question
            # before answering. Never shown to the user.
            "understanding": {"type": "string"},
            "answer": {"type": "string"},
            "citations": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["understanding", "answer", "citations"],
        "additionalProperties": False,
    }

    def __init__(self, model=DEFAULT_MODEL, endpoint=DEFAULT_ENDPOINT, timeout=180,
                 schema=ANSWER_SCHEMA, num_predict=400, temperature=0.2):
        if not model or not isinstance(model, str):
            raise ValueError("model must be a non-empty local model name")
        self.model = model
        self.endpoint = _validate_endpoint(endpoint)
        self.timeout = timeout
        self.schema = schema
        self.options = {"temperature": temperature, "num_ctx": 4096, "num_predict": num_predict}

    def __call__(self, prompt, on_text=None):
        """Return the parsed JSON reply. on_text(raw_so_far) is called as tokens stream in."""
        payload = {
            "model": self.model,
            "stream": on_text is not None,
            "think": False,
            "format": self.schema,
            "messages": [
                {"role": "system", "content": "Follow the user's instruction and return only the required JSON object."},
                {"role": "user", "content": prompt},
            ],
            "options": self.options,
        }
        request = urllib.request.Request(
            f"{self.endpoint}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                if on_text is None:
                    body = json.loads(response.read().decode("utf-8"))
                else:
                    # Ollama streams one JSON object per line, each holding the next piece of text.
                    content = ""
                    for line in response:
                        if line.strip():
                            content += json.loads(line)["message"]["content"]
                            on_text(content)
                    body = {"message": {"content": content}}
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            raise ModelUnavailableError(
                f"Could not reach local Ollama at {self.endpoint}: {exc}"
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as exc:
            raise ModelUnavailableError("Ollama returned an invalid response") from exc
        try:
            return json.loads(body["message"]["content"])
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            sample = str(body.get("message", {}).get("content", ""))[:240]
            raise InvalidModelResponseError(
                f"Model did not return valid JSON; response began: {sample!r}"
            ) from exc


_ANSWER_START = re.compile(r'"answer"\s*:\s*"')


def partial_answer(raw):
    """Decode the "answer" string from a JSON reply that is still streaming in."""
    match = _ANSWER_START.search(raw)
    if not match:
        return ""
    text, i = [], match.end()
    while i < len(raw):
        char = raw[i]
        if char == '"':
            break
        if char == "\\":
            escape = raw[i:i + 6] if raw[i + 1:i + 2] == "u" else raw[i:i + 2]
            if len(escape) < (6 if raw[i + 1:i + 2] == "u" else 2):
                break  # escape cut off mid-stream; wait for the rest
            try:
                text.append(json.loads(f'"{escape}"'))
            except json.JSONDecodeError:
                text.append(escape)
            i += len(escape)
            continue
        text.append(char)
        i += 1
    return "".join(text)


def build_prompt(question, evidence, concern=None, transcript=""):
    """Build the bounded evidence prompt.

    evidence is (id, reference, text) tuples, or (passage_reference, [those tuples])
    groups so the model sees each verse inside its surrounding passage.
    """
    groups = evidence if evidence and isinstance(evidence[0][1], list) else [(None, evidence)]
    verses = "\n\n".join(
        (f"Passage {heading}:\n" if heading else "")
        + "\n".join(f"[{evidence_id}] {reference}: {text}" for evidence_id, reference, text in items)
        for heading, items in groups
    )
    safety_note = f"\nIMPORTANT: {CONCERN_GUIDANCE[concern]}\n" if concern else ""
    conversation = (f"Conversation so far (answer the latest message in light of it):\n{transcript}\n\n"
                    if transcript else "")
    return f"""You are Discern, a Bible-study companion. Talk like a caring, wise friend, not a chatbot: respond to what the person actually means, in plain, warm language, and keep it short. Don't seize on a single word. If what they mean is unclear, respond to what is clear and gently ask what they mean instead of assuming.
{safety_note}
Use only the Scripture evidence below for biblical claims. Read each verse within its passage and never use a verse to mean something its surrounding verses do not support. Do not invent Bible references, quotations, or evidence IDs. Cite only the few verses you actually rely on, inline right after the sentence they support, exactly like [E1] (one ID per bracket). Never write Bible references such as "Luke 12:22" in your text: the app shows the reference for each [E#] marker, and a reference without a marker cannot be checked. Put those same IDs in the citations array.

Make it clear which parts are what a passage says and which are your own suggested application. Do not present one disputed Christian interpretation as universal; acknowledge meaningful disagreement where relevant. Do not claim spiritual authority or replace the person's judgment. If the passages do not address the question (for example it asks about predictions, facts outside Scripture, another person's private thoughts, or is too vague to understand), return an empty citations array instead of answering.

Return a JSON object with three fields. First "understanding": one sentence, in your own words, of what the person is really asking or needing, read in light of the whole conversation (for example, someone asking how to stop comparing themselves to their friends wants freedom from comparison, not advice about choosing friends). Then "answer", which must respond to that understanding. Then "citations", an array of the evidence IDs used. Cite only the evidence IDs below.

{conversation}User's latest message:
{question}

Scripture evidence:
{verses}
"""


def validate_citations(response, evidence_by_id):
    if not isinstance(response, dict):
        raise InvalidModelResponseError("Model response must be a JSON object")
    answer = response.get("answer")
    citation_ids = response.get("citations")
    if not isinstance(answer, str) or not answer.strip():
        raise InvalidModelResponseError("Model response has no answer text")
    markers = _marker_ids(answer)
    if not markers and (not isinstance(citation_ids, list) or not citation_ids):
        raise InvalidModelResponseError("Model must cite at least one evidence ID")
    # Inline markers show which verse backs which sentence, so they win over the list.
    # Small models garble the list ("[E2]", 'E15"'), so clean it when it's all we have.
    candidates = markers or [str(item).strip(' []"\'') for item in citation_ids]
    # Invented IDs are dropped, not fatal: every verse shown still comes from the database.
    valid = [item for item in dict.fromkeys(candidates) if item in evidence_by_id]
    if not valid:
        raise InvalidModelResponseError("Model cited unknown evidence ID")
    if not markers:
        # Without inline markers the list is often every ID it was given; keep the first few.
        # shortcut: first 4 listed, not the most relevant; markers are the real fix (prompt).
        valid = valid[:MAX_UNMARKED_CITATIONS]
    return tuple(evidence_by_id[item] for item in valid)


def _question_terms(question):
    """Extract bounded lexical terms and undo common English suffixes."""
    stop_words = {
        "a", "about", "am", "an", "and", "are", "as", "at", "be", "been",
        "being", "but", "can", "could", "did", "do", "does", "for", "from",
        "get", "had", "has", "have", "having", "he", "her", "him", "his", "how", "i",
        "if", "in", "into", "is", "it", "me", "my", "of", "on", "or", "our",
        "she", "should", "someone", "that", "the", "their", "them", "there",
        "they", "this", "to", "trouble", "was", "we", "were", "what", "when", "who",
        "why", "will", "with", "would", "you", "your", "im", "ive", "youre",
    }
    terms = []
    for token in re.findall(r"[a-z0-9]+", question.casefold()):
        if len(token) < 3 or token in stop_words:
            continue
        if token.endswith("ness") and len(token) > 7:
            token = token[:-4]
        elif token.endswith("ing") and len(token) > 5:
            token = token[:-3]
            if token.endswith("v"):
                token += "e"
            elif len(token) > 2 and token[-1] == token[-2]:
                token = token[:-1]
        elif token.endswith("ies") and len(token) > 4:
            token = token[:-3] + "y"
        elif token.endswith("s") and not token.endswith("ss") and len(token) > 4:
            token = token[:-1]
        if token not in terms:
            terms.append(token)
        if len(terms) >= 8:
            break
    return terms


def _retrieve_question(question, *, limit, translation, db_path):
    """Hybrid semantic+lexical when a verse embedding index exists, else lexical."""
    from semantic import has_index, hybrid_search

    if has_index(db_path, translation):
        return hybrid_search(question, limit=limit, translation=translation, db_path=db_path)
    return _lexical_retrieve(question, limit=limit, translation=translation, db_path=db_path)


def _retrieve_passages(question, *, limit, translation, db_path):
    """Passages (tuples of Verse) to show the model, best first."""
    from semantic import has_passage_index, passage_search

    if has_passage_index(db_path, translation):
        return passage_search(question, limit=min(limit, 3), translation=translation, db_path=db_path)
    # Fallback: verse hits widened by one verse each side.
    return [
        get_passage_context(result.verse.reference, before=1, after=1,
                            translation=translation, db_path=db_path).verses
        for result in _retrieve_question(question, limit=limit, translation=translation, db_path=db_path)
    ]


def _lexical_retrieve(question, *, limit, translation, db_path):
    """Use strict AND first, then combine safe single-term FTS hits."""
    results = search_scripture(question, limit=limit, translation=translation, db_path=db_path)
    if results:
        return results
    combined = {}
    for position, term in enumerate(_question_terms(question)):
        term_results = search_scripture(term, limit=limit, translation=translation, db_path=db_path)
        for result in term_results:
            current = combined.get(result.verse.verse_id)
            candidate = (position, result.rank, result)
            if current is None or candidate[:2] < current[:2]:
                combined[result.verse.verse_id] = candidate
    return [row[2] for row in sorted(combined.values(), key=lambda row: (row[0], row[1]))[:limit]]


def answer_question(
    question,
    *,
    db_path=DB_PATH,
    model=DEFAULT_MODEL,
    translation="WEBP",
    limit=MAX_SEARCH_RESULTS,
    generator=None,
    classifier=None,
    on_event=None,
    history=(),
):
    """Screen for crisis, retrieve evidence, ask a local model, then validate citation IDs.

    history: earlier messages, oldest first, as {"role": "user" | "assistant", "text": str}.

    on_event(dict) receives progress for streaming UIs: {"type": "status", "stage": ...},
    {"type": "evidence", "refs": {id: reference}}, {"type": "text", "text": answer_so_far},
    {"type": "reset"} when a garbled draft is retried. The return value is the final word.
    """
    emit = on_event or (lambda event: None)
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be a non-empty string")
    if len(question) > MAX_QUESTION_LENGTH:
        raise ValueError(f"question must be at most {MAX_QUESTION_LENGTH} characters")
    history = _clean_history(history)
    transcript = _transcript(history)

    # Either check only raises a flag; the answer model is told, and help lines are attached.
    concern, footer, category = None, "", None
    emit({"type": "status", "stage": "reading"})
    # Check earlier messages too: a flag raised a few messages ago still matters now.
    earlier = [m["text"] for m in history if m["role"] == "user"]
    crisis = next(filter(None, (crisis_response(text) for text in [question, *reversed(earlier)])), None)
    if crisis:
        concern = crisis[0]
    else:
        classify = classifier or ModelCrisisClassifier(
            model, endpoint=os.environ.get("DISCERN_OLLAMA_ENDPOINT", DEFAULT_ENDPOINT))
        try:
            category = classify(question.strip(), transcript) if transcript else classify(question.strip())
            concern = category if category in CRISIS_MESSAGES else None
        except Exception:  # model down or garbled: fail toward safety, not silence
            footer = SAFETY_FOOTER

    # Backstop: a real question must never skip Scripture, and pleasantries are short.
    # shortcut: word count, not meaning; revisit if short real questions get misread as chat.
    if category == "chat" and len(question.split()) > 4:
        category = "none"
    # Ask "what's going on?" only until they've said: once any message explains, answer instead.
    # shortcut: "explains" = more than 10 words; revisit if short explanations get asked about again.
    if category == "open" and any(len(text.split()) > 10 for text in [question, *earlier]):
        category = "none"
    if category in CHAT_GUIDANCE:
        return _chat(question.strip(), category, transcript, model=model, generator=generator,
                     emit=emit, stream=on_event is not None)

    # A follow-up like "so what do I do then" has no searchable content of its own.
    search_text = " ".join([*earlier[-1:], question.strip()])
    try:
        result = _answer(question.strip(), concern, transcript, search_text, db_path=db_path, model=model,
                         translation=translation, limit=limit, generator=generator, emit=emit,
                         stream=on_event is not None)
    except ConversationError:
        if not concern:
            raise
        # Never leave a flagged person with an error: fall back to the human-written message.
        return ConversationAnswer(question=question.strip(), answer=CRISIS_MESSAGES[concern],
                                  citations=(), model="safety-fallback", concern=concern)
    answer = result.answer + (HELP_LINES[concern] if concern else footer)
    return ConversationAnswer(question=result.question, answer=answer, citations=result.citations,
                              context=result.context, model=result.model, concern=concern)


MAX_HISTORY = 6  # messages; enough for follow-ups without crowding the 4096-token context
MAX_HISTORY_TEXT = 600  # characters per message


def _clean_history(history):
    """Keep only well-formed recent messages; history comes from the phone, so trust nothing."""
    cleaned = []
    for item in history or ():
        if (isinstance(item, dict) and item.get("role") in ("user", "assistant")
                and isinstance(item.get("text"), str) and item["text"].strip()):
            cleaned.append({"role": item["role"], "text": item["text"].strip()[:MAX_HISTORY_TEXT]})
    return cleaned[-MAX_HISTORY:]


def _transcript(history):
    return "\n".join(("Them: " if m["role"] == "user" else "You (Discern): ") + m["text"] for m in history)


CHAT_GUIDANCE = {
    "chat": "They just sent a greeting or small talk. Reply the way a friend would and match their tone. "
            "You can invite them to share what's on their mind, but don't assume they need help.",
    "meta": "They're asking about the conversation itself, such as whether you understood them or saying you "
            "got it wrong. Don't defend or repeat your last answer. In your own words, say in one sentence what "
            "you now think they were asking or going through, based on the conversation, and ask whether that's "
            "right or what you missed.",
    "open": "They've said they're struggling or how they feel, but not what is going on. Don't give advice or "
            "answers yet. Respond like a caring friend: acknowledge it warmly in a few words, then gently ask "
            "what's going on or what's been weighing on them. Keep it to one question.",
}

CHAT_PROMPT = """You are Discern, a Bible-study companion who talks like a warm, caring friend.
{guidance}
Reply briefly (one or two short sentences) and naturally, like a text from a friend, not a chatbot.
Do not quote, cite, or make any claims about the Bible or God's views here; that only happens once you know what they're asking.
{transcript}
Return a JSON object with a string field "answer".

Their latest message:
{question}"""

CHAT_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}


def _chat(question, category, transcript, *, model, generator, emit, stream):
    """Short friendly reply, no Scripture: small talk ("chat"), or asking what's wrong ("open")."""
    generate = generator or OllamaGenerator(
        model=model, endpoint=os.environ.get("DISCERN_OLLAMA_ENDPOINT", DEFAULT_ENDPOINT),
        schema=CHAT_SCHEMA, num_predict=120, temperature=0.6,
    )
    emit({"type": "status", "stage": "writing"})

    def on_text(raw):
        emit({"type": "text", "text": partial_answer(raw)})

    prompt = CHAT_PROMPT.format(
        guidance=CHAT_GUIDANCE[category], question=question,
        transcript=f"\nConversation so far:\n{transcript}\n" if transcript else "",
    )
    response = generate(prompt, on_text=on_text) if stream else generate(prompt)
    answer = response.get("answer") if isinstance(response, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        answer = {
            "open": "I'm sorry it's been hard. Do you want to tell me what's going on?",
            "meta": "I might have missed what you meant. Could you tell me again, in your own words?",
        }.get(category, "Hi! It's good to hear from you. What's on your mind today?")
    # A chat reply must not carry Bible claims without verses; drop any stray citation markers.
    answer = _CITATION_MARKER.sub("", answer).strip()
    return ConversationAnswer(question=question, answer=answer, citations=(),
                              model="chat:" + (model if generator is None else getattr(generator, "model", "injected")))


def _answer(question, concern, transcript, search_text, *, db_path, model, translation, limit, generator, emit, stream):
    """Retrieve passages, generate, and validate citations."""
    emit({"type": "status", "stage": "searching"})
    passages = _retrieve_passages(search_text, limit=limit, translation=translation, db_path=db_path)
    if not passages:
        raise NoEvidenceError(NO_ANSWER_NUDGE)
    return cited_answer(question, passages,
                        lambda evidence: build_prompt(question, evidence, concern=concern, transcript=transcript),
                        model=model, generator=generator, emit=emit, stream=stream)


def cited_answer(question, passages, make_prompt, *, model, generator, emit, stream, schema=None):
    """Number the verses of passages as evidence, generate with make_prompt(evidence), validate citations.

    Shared by Ask (searched passages) and Learn (hand-picked lesson passages).
    """
    evidence_by_id = {}
    passage_of = {}
    prompt_evidence = []
    verse_ids = set()
    for verses in passages:
        verses = [v for v in verses if not v.note_only and v.verse_id not in verse_ids]
        verses = verses[:MAX_EVIDENCE - len(evidence_by_id)]
        if not verses:
            continue
        heading = passage_reference(verses)
        items = []
        for verse in verses:
            verse_ids.add(verse.verse_id)
            evidence_id = f"E{len(evidence_by_id) + 1}"
            evidence_by_id[evidence_id] = Citation(
                evidence_id=evidence_id,
                reference=verse.reference,
                text=verse.text,
                translation=verse.translation,
            )
            passage_of[evidence_id] = heading
            items.append((evidence_id, verse.reference, verse.text))
        prompt_evidence.append((heading, items))

    if not evidence_by_id:
        raise NoEvidenceError(NO_ANSWER_NUDGE)
    generate = generator or OllamaGenerator(
        model=model,
        endpoint=os.environ.get("DISCERN_OLLAMA_ENDPOINT", DEFAULT_ENDPOINT),
        **({"schema": schema} if schema else {}),
    )
    prompt = make_prompt(prompt_evidence)
    emit({"type": "evidence", "refs": {eid: c.reference for eid, c in evidence_by_id.items()}})
    emit({"type": "status", "stage": "writing"})
    shown = [""]

    def on_text(raw):
        text = partial_answer(raw)
        if text != shown[0]:
            shown[0] = text
            emit({"type": "text", "text": text})

    for attempt in range(2):  # small models occasionally garble citations; retry once
        if attempt:
            emit({"type": "reset"})
            shown[0] = ""
        # Only stream when someone is listening; injected test generators take just the prompt.
        response = generate(prompt, on_text=on_text) if stream else generate(prompt)
        if isinstance(response, dict) and response.get("citations") == [] \
                and not _marker_ids(str(response.get("answer", ""))):
            # Model declined; never show its uncited text.
            raise NoEvidenceError(NO_ANSWER_NUDGE)
        try:
            citations = validate_citations(response, evidence_by_id)
            break
        except InvalidModelResponseError:
            if attempt:
                raise
    return ConversationAnswer(
        question=question,
        answer=_split_markers(response["answer"].strip()),
        citations=citations,
        context=tuple(dict.fromkeys(passage_of[c.evidence_id] for c in citations)),
        model=model if generator is None else getattr(generator, "model", "injected"),
    )
