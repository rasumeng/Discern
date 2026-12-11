"""The one place Discern talks to a language model.

Every model call (answers, Learn lessons, small-talk replies, the model crisis check)
goes through make_generator(), so switching from the local Ollama model to a cloud
model is a setting, not a code change:

    DISCERN_PROVIDER=ollama   (default) local Ollama, DISCERN_OLLAMA_ENDPOINT, localhost only
    DISCERN_PROVIDER=openai   any OpenAI-compatible Chat Completions API:
                              DISCERN_CLOUD_API_KEY (required, never commit it),
                              DISCERN_CLOUD_BASE_URL (default https://api.openai.com/v1)
    DISCERN_MODEL             model name; --model on the command line wins over it

The contract every provider meets, so the phone app can mirror it in TypeScript
(see docs/mobile-local-model-plan.md):

    generate = make_generator(model, schema=..., num_predict=..., temperature=...)
    reply = generate(prompt)                  # dict matching schema
    reply = generate(prompt, on_text=fn)      # same, calling fn(raw_json_so_far) as text streams
    generate.model                            # name shown in answers

Query embeddings (semantic.py) stay on local Ollama whatever the provider: they
must come from the same model that built the stored vectors.

A provider raises ModelUnavailableError when it can't be reached and
InvalidModelResponseError when its reply isn't the JSON object asked for.
Tests pass their own fake generator; none of them call a real model.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_MODEL = "qwen2.5:0.5b"
DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
DEFAULT_CLOUD_BASE_URL = "https://api.openai.com/v1"
SYSTEM_PROMPT = "Follow the user's instruction and return only the required JSON object."

DEFAULT_SCHEMA = {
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


# Errors live here so adapters can raise them; conversation.py re-exports them.
class ConversationError(Exception):
    """Base exception for conversation failures."""


class ModelUnavailableError(ConversationError):
    """The model runtime or requested model is unavailable."""


class InvalidModelResponseError(ConversationError):
    """The model response is malformed or cites unprovided evidence."""


def _validate_endpoint(endpoint):
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Ollama endpoint must use HTTP on localhost; remote endpoints are disabled")
    return endpoint.rstrip("/")


def _parse_reply(content):
    try:
        return json.loads(content)
    except (TypeError, json.JSONDecodeError) as exc:
        raise InvalidModelResponseError(
            f"Model did not return valid JSON; response began: {str(content)[:240]!r}"
        ) from exc


class OllamaGenerator:
    """Minimal stdlib-only client for a local Ollama chat endpoint."""

    ANSWER_SCHEMA = DEFAULT_SCHEMA

    def __init__(self, model=DEFAULT_MODEL, endpoint=DEFAULT_ENDPOINT, timeout=180,
                 schema=DEFAULT_SCHEMA, num_predict=400, temperature=0.2):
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
                {"role": "system", "content": SYSTEM_PROMPT},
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
        message = body.get("message") if isinstance(body, dict) else None
        return _parse_reply(message.get("content") if isinstance(message, dict) else None)


class OpenAICompatibleGenerator:
    """Cloud adapter for any API that speaks OpenAI-style Chat Completions with JSON-schema output.

    stdlib only, like the Ollama client. The key comes from the caller (make_generator
    reads DISCERN_CLOUD_API_KEY) and is never logged or put in error messages.
    """

    def __init__(self, model, *, api_key, base_url=DEFAULT_CLOUD_BASE_URL, timeout=180,
                 schema=DEFAULT_SCHEMA, num_predict=400, temperature=0.2):
        if not model or not isinstance(model, str):
            raise ValueError("model must be a non-empty model name; set DISCERN_MODEL or pass --model")
        if not api_key:
            raise ValueError("DISCERN_CLOUD_API_KEY must be set to use a cloud model")
        parsed = urllib.parse.urlparse(base_url)
        local = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            raise ValueError("Cloud base URL must use HTTPS")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.schema = schema
        self.num_predict = num_predict
        self.temperature = temperature
        self._api_key = api_key

    def __repr__(self):
        return f"OpenAICompatibleGenerator(model={self.model!r}, base_url={self.base_url!r})"

    def __call__(self, prompt, on_text=None):
        payload = {
            "model": self.model,
            "stream": on_text is not None,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": self.temperature,
            "max_completion_tokens": self.num_predict,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "reply", "schema": self.schema, "strict": True},
            },
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                if on_text is None:
                    body = json.loads(response.read().decode("utf-8"))
                    content = body["choices"][0]["message"]["content"]
                else:
                    # Server-sent events: "data: {...}" lines, ending with "data: [DONE]".
                    content = ""
                    for line in response:
                        line = line.decode("utf-8").strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        choices = json.loads(data).get("choices") or [{}]
                        piece = (choices[0].get("delta") or {}).get("content")
                        if piece:
                            content += piece
                            on_text(content)
        except urllib.error.HTTPError as exc:
            # 401/403 bad key, 404 unknown model, 429 rate limit or out of credit, 5xx outage.
            raise ModelUnavailableError(f"Cloud model {self.model} refused the request: HTTP {exc.code}") from exc
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            raise ModelUnavailableError(f"Could not reach the cloud model at {self.base_url}: {exc}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise ModelUnavailableError("The cloud model returned an invalid response") from exc
        return _parse_reply(content)


PROVIDERS = ("ollama", "openai")


def provider_name():
    provider = os.environ.get("DISCERN_PROVIDER", "").strip().lower() or "ollama"
    if provider not in PROVIDERS:
        raise ValueError(f"DISCERN_PROVIDER must be one of {', '.join(PROVIDERS)}, not {provider!r}")
    return provider


def resolve_model(model=None):
    """--model, else DISCERN_MODEL, else the local default (cloud providers have no default)."""
    model = model or os.environ.get("DISCERN_MODEL", "").strip()
    if model:
        return model
    if provider_name() == "ollama":
        return DEFAULT_MODEL
    raise ValueError("Set DISCERN_MODEL (or pass --model) to choose a cloud model")


def make_generator(model=None, *, schema=DEFAULT_SCHEMA, num_predict=400, temperature=0.2, timeout=180):
    """Build the configured provider's generator. See the module docstring for settings."""
    model = resolve_model(model)
    options = {"schema": schema, "num_predict": num_predict, "temperature": temperature, "timeout": timeout}
    if provider_name() == "openai":
        return OpenAICompatibleGenerator(
            model,
            api_key=os.environ.get("DISCERN_CLOUD_API_KEY", "").strip(),
            base_url=os.environ.get("DISCERN_CLOUD_BASE_URL", "").strip() or DEFAULT_CLOUD_BASE_URL,
            **options,
        )
    return OllamaGenerator(model, endpoint=os.environ.get("DISCERN_OLLAMA_ENDPOINT", DEFAULT_ENDPOINT), **options)
