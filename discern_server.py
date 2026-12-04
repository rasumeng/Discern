"""Small HTTP API so the phone app can use the local chat on this PC.

python discern_server.py --model qwen3.5:2b
Listens on all network interfaces so a phone on the same Wi-Fi can reach it.
shortcut: no auth and plain HTTP; fine on a home network, not on public Wi-Fi or the internet.
"""

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

from conversation import (
    DEFAULT_MODEL,
    InvalidModelResponseError,
    ModelUnavailableError,
    NoEvidenceError,
    answer_question,
)
from retrieval.errors import RetrievalError

MAX_BODY = 8_000


def handle_ask(body, model):
    """Return (status, payload) for one question; kept separate from HTTP for testing."""
    try:
        question = json.loads(body).get("question")
    except (json.JSONDecodeError, AttributeError):
        return 400, {"kind": "bad_request", "message": "Send JSON like {\"question\": \"...\"}"}
    try:
        result = answer_question(question, model=model)
    except NoEvidenceError as exc:
        return 200, {"kind": "no_answer", "message": str(exc)}
    except ModelUnavailableError:
        return 503, {"kind": "model_unavailable", "message": "The local model isn't running on the PC. Start Ollama and try again."}
    except InvalidModelResponseError:
        return 502, {"kind": "model_error", "message": "The model gave an answer that couldn't be checked against Scripture. Please try again."}
    except (ValueError, RetrievalError) as exc:
        return 400, {"kind": "bad_request", "message": str(exc)}
    payload = result.to_dict()
    payload["kind"] = "crisis" if result.model.startswith("safety") else "answer"
    return 200, payload


def make_handler(model):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, payload):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/api/health":
                return self._send(200, {"ok": True, "model": model})
            self._send(404, {"kind": "not_found", "message": "Unknown path"})

        def do_POST(self):
            if self.path != "/api/ask":
                return self._send(404, {"kind": "not_found", "message": "Unknown path"})
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._send(413 if length > MAX_BODY else 400,
                                  {"kind": "bad_request", "message": "Question is missing or too long"})
            self._send(*handle_ask(self.rfile.read(length), model))

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    # Single-threaded on purpose: one local model answers one question at a time.
    server = HTTPServer((args.host, args.port), make_handler(args.model))
    print(f"Discern API on http://{args.host}:{args.port} using {args.model}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
