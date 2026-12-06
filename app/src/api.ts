// The one place the app asks a question. Today it calls the Discern server on
// your PC; later this is where an on-device model plugs in instead.

import { fetch } from 'expo/fetch';

export type Citation = { evidence_id: string; reference: string; text: string; translation: string };

export type Reply =
  | {
      kind: 'answer';
      answer: string;
      citations: Citation[];
      context: string[];
      model: string;
      concern: 'suicide' | 'abuse' | null; // a safety check flagged this question
    }
  | { kind: 'crisis'; answer: string; concern: 'suicide' | 'abuse' } // fixed message when no answer could be made
  | { kind: 'chat'; answer: string } // reply to a greeting or small talk: no Scripture
  | { kind: 'no_answer' | 'model_unavailable' | 'model_error' | 'bad_request' | 'offline'; message: string };

// Progress while an answer is on its way (see answer_question's on_event on the server).
export type Progress =
  | { type: 'status'; stage: 'reading' | 'searching' | 'writing' }
  | { type: 'evidence'; refs: Record<string, string> } // evidence ID -> verse reference
  | { type: 'text'; text: string } // the answer so far
  | { type: 'reset' }; // the draft failed checks; a new one is coming

// Set EXPO_PUBLIC_DISCERN_API in app/.env to your PC's address on the Wi-Fi network.
export const API_URL = process.env.EXPO_PUBLIC_DISCERN_API ?? 'http://192.168.1.201:8765';

export type Message = { role: 'user' | 'assistant'; text: string };

export function ask(
  question: string,
  history: Message[], // earlier messages, oldest first, so follow-ups make sense
  onProgress: (p: Progress) => void,
): Promise<Reply> {
  return stream('/api/ask/stream', { question, history }, onProgress);
}

export type Lesson = { id: string; kind: string; title: string; summary: string; steps: string[] };

export async function lessons(): Promise<Lesson[] | null> {
  try {
    const response = await fetch(`${API_URL}/api/lessons`);
    return (await response.json()).lessons;
  } catch {
    return null; // offline: the screen says so
  }
}

// One part of a guided lesson; replies just like ask().
export function learn(lesson: string, step: number, onProgress: (p: Progress) => void): Promise<Reply> {
  return stream('/api/learn/stream', { lesson, step }, onProgress);
}

async function stream(path: string, body: object, onProgress: (p: Progress) => void): Promise<Reply> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 120_000); // small local models can be slow
  try {
    // expo/fetch, unlike the built-in fetch, can read the response while it is still arriving.
    const response = await fetch(`${API_URL}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!response.body) throw new Error('no response body');
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? ''; // keep a half-received line for the next chunk
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === 'done') {
          const { type: _type, ...reply } = event;
          return reply as Reply;
        }
        onProgress(event as Progress);
      }
    }
    throw new Error('stream ended without an answer');
  } catch {
    return {
      kind: 'offline',
      message: `Couldn't reach Discern at ${API_URL}. Check that the PC server is running and your phone is on the same Wi-Fi.`,
    };
  } finally {
    clearTimeout(timer);
  }
}
