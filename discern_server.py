"""Small HTTP API so the phone app can use the local chat on this PC.

python discern_server.py --model qwen3.5:2b
The model provider (local Ollama by default, or a cloud model) is set in llm.py's settings.
Listens on all network interfaces so a phone on the same Wi-Fi can reach it.
shortcut: no auth and plain HTTP; fine on a home network, not on public Wi-Fi or the internet.
"""

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

from conversation import (
    InvalidModelResponseError,
    ModelUnavailableError,
    NoEvidenceError,
    answer_question,
)
from learn import lesson_list, teach
from llm import provider_name, resolve_model
from retrieval.errors import RetrievalError

MAX_BODY = 16_000  # question plus a few earlier messages


def handle_ask(body, model, on_event=None):
    """Return (status, payload) for one question; kept separate from HTTP for testing."""
    try:
        request = json.loads(body)
        question, history = request.get("question"), request.get("history") or []
    except (json.JSONDecodeError, AttributeError):
        return 400, {"kind": "bad_request", "message": "Send JSON like {\"question\": \"...\"}"}
    return _reply(lambda: answer_question(question, model=model, on_event=on_event,
                                          history=history if isinstance(history, list) else []))


def handle_learn(body, model, on_event=None):
    """One step of a lesson: {"lesson": id, "step": 0-based index}."""
    try:
        request = json.loads(body)
        lesson, step = request.get("lesson"), request.get("step")
    except (json.JSONDecodeError, AttributeError):
        return 400, {"kind": "bad_request", "message": "Send JSON like {\"lesson\": \"ruth\", \"step\": 0}"}
    return _reply(lambda: teach(lesson, step, model=model, on_event=on_event))


def _reply(run):
    try:
        result = run()
    except NoEvidenceError as exc:
        return 200, {"kind": "no_answer", "message": str(exc)}
    except ModelUnavailableError:
        return 503, {"kind": "model_unavailable", "message": "The model isn't available right now. Please try again in a moment."
                     if provider_name() != "ollama" else "The local model isn't running on the PC. Start Ollama and try again."}
    except InvalidModelResponseError:
        return 502, {"kind": "model_error", "message": "The model gave an answer that couldn't be checked against Scripture. Please try again."}
    except (ValueError, RetrievalError) as exc:
        return 400, {"kind": "bad_request", "message": str(exc)}
    payload = result.to_dict()
    payload["kind"] = (
        "crisis" if result.model == "safety-fallback"
        else "chat" if result.model.startswith("chat:")
        else "answer"
    )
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
            if self.path == "/api/lessons":
                return self._send(200, {"lessons": lesson_list()})
            self._send(404, {"kind": "not_found", "message": "Unknown path"})

        def do_POST(self):
            handle = {"/api/ask": handle_ask, "/api/learn": handle_learn}.get(self.path.removesuffix("/stream"))
            if handle is None:
                return self._send(404, {"kind": "not_found", "message": "Unknown path"})
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._send(413 if length > MAX_BODY else 400,
                                  {"kind": "bad_request", "message": "Question is missing or too long"})
            body = self.rfile.read(length)
            if not self.path.endswith("/stream"):
                return self._send(*handle(body, model))
            # Stream: one JSON event per line, ending with {"type": "done", ...final reply}.
            # HTTP/1.0 with no Content-Length, so closing the connection ends the stream.
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.end_headers()

            def write(event):
                self.wfile.write(json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n")
                self.wfile.flush()

            try:
                _, payload = handle(body, model, on_event=write)
                write({"type": "done", **payload})
            except (BrokenPipeError, ConnectionResetError):
                pass  # phone left mid-answer

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", help="model name (default: DISCERN_MODEL, else the local default)")
    args = parser.parse_args()
    model = resolve_model(args.model)  # fail at startup, not on the first question, if unset
    # Single-threaded on purpose: one local model answers one question at a time.
    server = HTTPServer((args.host, args.port), make_handler(model))
    print(f"Discern API on http://{args.host}:{args.port} using {provider_name()} model {model}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
