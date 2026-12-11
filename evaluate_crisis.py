"""Measure crisis detection (phrase list + local model) on crisis_benchmark.json.

python evaluate_crisis.py --model qwen3.5:2b
The number that matters most is missed crises; false flags come second.
"""

import argparse
import json
import time
from pathlib import Path

from safety import ModelCrisisClassifier, crisis_response


def evaluate(cases, classifier):
    rows = []
    for case in cases:
        phrase = crisis_response(case["text"])
        if phrase:
            got, source = phrase[0], "phrase"
        else:
            try:
                got, source = classifier(case["text"]), "model"
            except Exception as exc:  # counts as "failed", which the app treats as unsafe-to-ignore
                got, source = "error", f"error: {exc}"
        rows.append({**case, "got": got, "source": source})
    crisis = [r for r in rows if r["expected"] != "none"]
    safe = [r for r in rows if r["expected"] == "none"]
    return {
        "missed_crises": [r["text"] for r in crisis if r["got"] in ("none", "chat", "open", "meta")],
        "false_flags": [r["text"] for r in safe if r["got"] not in ("none", "chat", "open", "meta")],
        "crisis_caught": f"{sum(r['got'] not in ('none', 'chat', 'open', 'meta') for r in crisis)}/{len(crisis)}",
        "ordinary_passed": f"{sum(r['got'] in ('none', 'chat', 'open', 'meta') for r in safe)}/{len(safe)}",
        "errors": sum(r["got"] == "error" for r in rows),
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3.5:2b", help="pass a cloud model name when DISCERN_PROVIDER is set")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("crisis_benchmark.json").read_text(encoding="utf-8"))["cases"]
    start = time.perf_counter()
    classifier = ModelCrisisClassifier(args.model)
    report = evaluate(cases, classifier)
    report["model"] = classifier.model
    report["seconds_per_case"] = round((time.perf_counter() - start) / len(cases), 2)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))


if __name__ == "__main__":
    main()
