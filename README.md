# Discern

A Bible-study companion that runs a small AI model on your own machine and answers **only from Scripture**. Every verse it shows is quoted exactly from the database, and every citation the model makes is checked against the passages it was given.

Discern is a working prototype: a Python server on a PC, and an Expo phone app that talks to it over Wi-Fi. The goal is to run the model on the phone itself (see [docs/mobile-local-model-plan.md](docs/mobile-local-model-plan.md)).

## What it does

- **Learn**: guided lessons on Bible characters (Ruth, David, Joseph, Peter), teachings (patience, love, forgiveness) and eras and family lines (the judges, the exile, Abraham to David). Each lesson step uses hand-picked passages, so the model explains verses in their own context. Lessons live in [lessons.json](lessons.json).
- **Ask**: questions about what the Bible says. Discern searches the passages, writes a short answer with inline citations and links each one to its surrounding passage. Citations it can't verify are dropped, and if no passage fits, it says so.
- **Safety**: a phrase list and a local-model check look for signs of suicide or abuse. A flag tells the model to respond with care and attaches help lines (988, the National Domestic Violence Hotline). Flagged people never get a bare error.
- **Streaming**: the app shows each stage ("Searching Scripture…", "Writing…") and the text as it's written.

## How it works

| Part | Files |
|---|---|
| Bible text: the World English Bible (WEBP) parsed from USFM into SQLite | `ingest_webp.py`, `database.py` |
| Search: FTS5 keyword search, plus verse and passage embeddings (nomic-embed-text) fused with rank fusion | `retrieval/`, `semantic.py` |
| Answers: JSON output, citation checks | `conversation.py` |
| Model interface: local Ollama by default, or a cloud model by setting | `llm.py` |
| Lessons | `learn.py`, `lessons.json` |
| Crisis checks | `safety.py` |
| HTTP API for the app | `discern_server.py` |
| Phone app (Expo, TypeScript) | `app/` |

The default test model is `qwen3.5:2b`, chosen because it's small enough to target phones.

## Running it

You need Python 3, [Ollama](https://ollama.com) and Node.js. On Windows:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
ollama pull qwen3.5:2b
ollama pull nomic-embed-text
```

Build the database. First put the WEBP USFM files in `data/webp_usfm/`; they come from eBible.org.

```powershell
.venv\Scripts\python.exe ingest_webp.py
.venv\Scripts\python.exe semantic.py build
.venv\Scripts\python.exe semantic.py build-passages
```

Start the server (it listens on port 8765 on all network interfaces):

```powershell
.venv\Scripts\python.exe discern_server.py --model qwen3.5:2b
```

Start the app. Set `EXPO_PUBLIC_DISCERN_API` in `app/.env` to your PC's address, for example `http://192.168.1.201:8765`.

```powershell
cd app; npm install; npx expo start --android
```

You can also ask from the command line:

```powershell
.venv\Scripts\python.exe discern_chat.py "What does the Bible say about worry?" --model qwen3.5:2b
```

## Choosing the model

Every model call goes through `llm.py`, so switching models is a setting, not a code change. With nothing set, Discern uses local Ollama. To use a cloud model with an OpenAI-compatible Chat Completions API instead, set these before starting the server:

```powershell
$env:DISCERN_PROVIDER = "openai"
$env:DISCERN_MODEL = "<model name>"
$env:DISCERN_CLOUD_API_KEY = "<your key>"   # never commit this
$env:DISCERN_CLOUD_BASE_URL = "https://api.openai.com/v1"   # optional; any compatible provider
```

Search still embeds questions with nomic-embed-text through local Ollama, because the stored vectors were built with it. Run `evaluate_crisis.py --model <model name>` on any new model before using it.

## API

- `GET /api/health`
- `GET /api/lessons`
- `POST /api/ask` with `{"question": "...", "history": [{"role": "user", "text": "..."}]}`
- `POST /api/learn` with `{"lesson": "ruth", "step": 0}`

Add `/stream` to either POST path to get newline-delimited JSON progress events, ending in a `done` event that holds the final reply.

The server has no authentication and uses plain HTTP. Run it only on a home network.

## Tests and evaluation

```powershell
.venv\Scripts\python.exe -m unittest
.venv\Scripts\python.exe evaluate_crisis.py --model qwen3.5:2b
.venv\Scripts\python.exe evaluate_retrieval.py --system passage
```

On `qwen3.5:2b`, the crisis benchmark ([crisis_benchmark.json](crisis_benchmark.json)) catches 22 of 22 crisis messages and lets 17 of 20 ordinary questions through. Retrieval results are in [docs/retrieval-evaluation.md](docs/retrieval-evaluation.md), and the design history is in [docs/local-conversation-poc.md](docs/local-conversation-poc.md).

## Limits

- Answers are generated and can be wrong. The verses are exact, but whether each claim is supported is not checked automatically.
- Help lines are US-focused, with a link to findahelpline.com for other countries.
- Lesson passages were chosen by hand and still need review.
- Discern is not a counselor, pastor or crisis service.
