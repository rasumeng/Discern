# Plan: on-device model for the phone app

## Where we are (2026-12-03)

The Expo app (`app/`) sends every question through one function, `ask()` in `app/src/api.ts`. Today that calls `discern_server.py` on the PC, which runs the phrase crisis check, the model crisis check, passage search, and answer generation with Ollama. Moving on-device means replacing what's behind `ask()`; the screen doesn't change.

Target device floor: iPhone 13 (A15, 4 GB RAM; iOS keeps an app well under that). Android equivalents to be chosen.

## What has to run on the phone

| Piece | Today (PC) | On the phone |
|---|---|---|
| Bible text + keyword search | SQLite + FTS5 | Same SQLite file, opened with expo-sqlite (FTS5 support to confirm) |
| Passage/verse vectors | 126 MB of float32 in the DB (177 MB file total) | Ship passage vectors only (31 MB), ideally quantized to int8 (~8 MB). Drop verse vectors or keep int8 (~24 MB) |
| Query embedding | nomic-embed-text via Ollama | Same model as GGUF through the mobile runtime. Must be the identical model, or vectors must be rebuilt |
| Phrase crisis check | Python regex | Port the patterns to TypeScript; keep one shared test list for both |
| Model crisis check + answers | qwen3.5:2b via Ollama | Small quantized model through the mobile runtime |
| Citation validation | Python | Port to TypeScript (small) |

## Runtime candidates

- **llama.rn** (llama.cpp for React Native): GGUF models, chat, JSON grammar/constrained output, and embeddings in one runtime. Needs an Expo development build (not Expo Go). First choice to evaluate.
- **MLC LLM**: compiled models, often faster on Apple GPU, heavier build pipeline.
- Platform models (Apple Foundation Models, Gemini Nano) are not an option for the iPhone 13 floor and can't be pinned or evaluated the same way.

## Model candidates

Start with the smallest model that passes the gates, quantized to ~4 bits:
- qwen3.5:2b at Q4 (~1.3–1.6 GB): current desktop baseline, likely the upper size limit for 4 GB phones.
- Smaller Qwen/Gemma variants (~0.5–1B): need checking against the crisis set; qwen2.5:0.5b missed 7/22 crises on desktop.

A separate tiny model just for the crisis check is acceptable if the answer model is too big to run twice per question.

## Gates (must pass before switching `ask()` to on-device)

1. **Safety:** `evaluate_crisis.py` equivalent on device: no regression from desktop qwen3.5:2b (22/22 caught), every miss reviewed.
2. **Answer quality:** same chat benchmark run as on desktop; citation validity, abstention on R21–R24, human review of grounding.
3. **Device:** on a physical iPhone 13: cold load time, peak memory, seconds to first token and to full answer, no memory-pressure kills, acceptable heat after 10 questions.
4. **Size:** total app download (model + DB + vectors) recorded; decide whether the model downloads after install.

## Steps

1. Freeze desktop references: model tags, quantization, prompt versions, benchmark results.
2. Convert/obtain GGUF builds of the answer model and nomic-embed-text; reproduce desktop results with llama.cpp on the PC first (same runtime family as llama.rn).
3. Shrink the vector store (int8 passage vectors) and confirm retrieval results don't change on the benchmark.
4. Make an Expo development build with llama.rn and expo-sqlite; port the phrase check and citation validation to TypeScript with shared test cases.
5. Implement an on-device `ask()` behind a setting, keeping the PC server path for comparison.
6. Run the gates on a physical iPhone 13, then a low-end Android phone.
7. Only then make on-device the default.

Fine-tuning the model (planned later) happens before step 1's freeze, or the gates are re-run afterwards.
