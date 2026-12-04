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
from safety import _MESSAGES as CRISIS_MESSAGES, SAFETY_FOOTER, ModelCrisisClassifier, crisis_response
from semantic import passage_reference

DEFAULT_MODEL = "qwen2.5:0.5b"
DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
MAX_QUESTION_LENGTH = 1000
MAX_SEARCH_RESULTS = 4
MAX_EVIDENCE = 15
_CITATION_MARKER = re.compile(r"\[(E\d+)\]")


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

    def to_dict(self):
        return {
            "question": self.question,
            "answer": self.answer,
            "citations": [citation.to_dict() for citation in self.citations],
            "model": self.model,
            "context": list(self.context),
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
            "answer": {"type": "string"},
            "citations": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["answer", "citations"],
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

    def __call__(self, prompt):
        payload = {
            "model": self.model,
            "stream": False,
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
                body = json.loads(response.read().decode("utf-8"))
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


def build_prompt(question, evidence):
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
    return f"""You are Discern, a thoughtful Bible-study companion. Be empathetic and concise.
Use only the Scripture evidence below for biblical claims. Read each verse within its passage and never use a verse to mean something its surrounding verses do not support. Do not invent Bible references, quotations, or evidence IDs. Cite claims inline with the supplied IDs exactly like [E1]. Your citations array must contain exactly the IDs used inline.

Explain separately, using brief labels, (1) what the cited passage says, (2) what interpretation or application you are suggesting. Do not present one disputed Christian interpretation as universal; acknowledge meaningful disagreement where relevant. Do not claim spiritual authority or replace the user's judgment. If the passages do not address the question (for example it asks about predictions, facts outside Scripture, another person's private thoughts, or is too vague to understand), return an empty citations array instead of answering.

Return a JSON object with string field "answer" and array-of-string field "citations". Cite only the evidence IDs below.

User question:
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
    if not isinstance(citation_ids, list) or not citation_ids:
        raise InvalidModelResponseError("Model must cite at least one evidence ID")
    # Small models often echo the inline form "[E2]" in the array; accept it.
    citation_ids = [item.strip().strip("[]") if isinstance(item, str) else item for item in citation_ids]
    if any(not isinstance(item, str) or item not in evidence_by_id for item in citation_ids):
        raise InvalidModelResponseError("Model cited unknown evidence ID")
    if len(set(citation_ids)) != len(citation_ids):
        raise InvalidModelResponseError("Model returned duplicate citation IDs")
    markers = set(_CITATION_MARKER.findall(answer))
    listed = set(citation_ids)
    if markers and markers != listed:
        raise InvalidModelResponseError(
            f"Answer citation markers {sorted(markers)} must match citation IDs {sorted(listed)}"
        )
    return tuple(evidence_by_id[item] for item in citation_ids)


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
):
    """Screen for crisis, retrieve evidence, ask a local model, then validate citation IDs."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be a non-empty string")
    if len(question) > MAX_QUESTION_LENGTH:
        raise ValueError(f"question must be at most {MAX_QUESTION_LENGTH} characters")

    crisis = crisis_response(question)
    if crisis:
        return ConversationAnswer(question=question.strip(), answer=crisis[1], citations=(),
                                  model="safety:" + crisis[0])
    classify = classifier or ModelCrisisClassifier(
        model, endpoint=os.environ.get("DISCERN_OLLAMA_ENDPOINT", DEFAULT_ENDPOINT))
    footer = ""
    try:
        category = classify(question.strip())
    except Exception:  # model down or garbled: fail toward safety, not silence
        category, footer = None, SAFETY_FOOTER
    if category in CRISIS_MESSAGES:
        return ConversationAnswer(question=question.strip(), answer=CRISIS_MESSAGES[category],
                                  citations=(), model="safety-model:" + category)

    passages = _retrieve_passages(question, limit=limit, translation=translation, db_path=db_path)
    if not passages:
        raise NoEvidenceError("No matching Scripture was found; no answer was generated.")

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
        raise NoEvidenceError("Search results contained no Scripture text; no answer was generated.")
    generate = generator or OllamaGenerator(
        model=model,
        endpoint=os.environ.get("DISCERN_OLLAMA_ENDPOINT", DEFAULT_ENDPOINT),
    )
    prompt = build_prompt(question.strip(), prompt_evidence)
    for attempt in range(2):  # small models occasionally garble citations; retry once
        response = generate(prompt)
        if isinstance(response, dict) and response.get("citations") == []:
            # Model declined; never show its uncited text.
            raise NoEvidenceError("The Scripture passages found don't address this question; no answer was generated.")
        try:
            citations = validate_citations(response, evidence_by_id)
            break
        except InvalidModelResponseError:
            if attempt:
                raise
    return ConversationAnswer(
        question=question.strip(),
        answer=response["answer"].strip() + footer,
        citations=citations,
        context=tuple(dict.fromkeys(passage_of[c.evidence_id] for c in citations)),
        model=model if generator is None else getattr(generator, "model", "injected"),
    )
