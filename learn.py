"""Learn mode: guided lessons over hand-picked passages.

Lessons live in lessons.json, each a few steps of fixed references. The model only
explains the passages it's given, so it can't pull a verse out of its context.
"""

import json
from pathlib import Path

from conversation import DEFAULT_MODEL, cited_answer
from database import DB_PATH
from retrieval import lookup_reference

LESSONS = json.loads((Path(__file__).parent / "lessons.json").read_text(encoding="utf-8"))
_BY_ID = {lesson["id"]: lesson for lesson in LESSONS}

LESSON_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "citations": {"type": "array", "items": {"type": "string"}}},
    "required": ["answer", "citations"],
    "additionalProperties": False,
}

LESSON_PROMPT = """You are Discern, a warm and clear Bible teacher guiding someone through a short lesson.

Lesson: {lesson}
This part: {step} (part {number} of {total})

Using only the passages below, explain what happens or what is taught, in plain language, in about 120 to 180 words. Stay with what the passages actually say, read in their own context; do not add events, names, or facts that are not in them. Where you draw out a lesson for today, say clearly that it is an application. Cite the verses you rely on inline, right after the sentence they support, exactly like [E1] (one ID per bracket), and put those IDs in the citations array. Never write Bible references such as "Ruth 1:16" in your text. End with one short question that helps them think about the passage.

Return a JSON object with "answer" and "citations".

Passages:
{verses}
"""


def lesson_list():
    """Lessons without their references, for the app's menu."""
    return [{"id": l["id"], "kind": l["kind"], "title": l["title"], "summary": l["summary"],
             "steps": [s["title"] for s in l["steps"]]} for l in LESSONS]


def teach(lesson_id, step, *, db_path=DB_PATH, model=DEFAULT_MODEL, translation="WEBP",
          generator=None, on_event=None):
    """Explain one step of a lesson; same result type and events as answer_question."""
    lesson = _BY_ID.get(lesson_id)
    if lesson is None:
        raise ValueError(f"Unknown lesson {lesson_id!r}")
    if not isinstance(step, int) or not 0 <= step < len(lesson["steps"]):
        raise ValueError(f"Lesson {lesson_id!r} has no step {step!r}")
    emit = on_event or (lambda event: None)
    part = lesson["steps"][step]
    emit({"type": "status", "stage": "reading"})
    passages = [list(lookup_reference(ref, translation=translation, db_path=db_path).verses) for ref in part["refs"]]

    def make_prompt(evidence):
        verses = "\n\n".join(f"Passage {heading}:\n" + "\n".join(f"[{eid}] {ref}: {text}" for eid, ref, text in items)
                             for heading, items in evidence)
        return LESSON_PROMPT.format(lesson=lesson["title"], step=part["title"], number=step + 1,
                                    total=len(lesson["steps"]), verses=verses)

    return cited_answer(f"{lesson['title']}: {part['title']}", passages, make_prompt, model=model,
                        generator=generator, emit=emit, stream=on_event is not None, schema=LESSON_SCHEMA)
