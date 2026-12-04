// The one place the app asks a question. Today it calls the Discern server on
// your PC; later this is where an on-device model plugs in instead.

export type Citation = { evidence_id: string; reference: string; text: string; translation: string };

export type Reply =
  | { kind: 'answer'; answer: string; citations: Citation[]; context: string[]; model: string }
  | { kind: 'crisis'; answer: string }
  | { kind: 'no_answer' | 'model_unavailable' | 'model_error' | 'bad_request' | 'offline'; message: string };

// Set EXPO_PUBLIC_DISCERN_API in app/.env to your PC's address on the Wi-Fi network.
export const API_URL = process.env.EXPO_PUBLIC_DISCERN_API ?? 'http://192.168.1.201:8765';

export async function ask(question: string): Promise<Reply> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 120_000); // small local models can be slow
  try {
    const response = await fetch(`${API_URL}/api/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
      signal: controller.signal,
    });
    return (await response.json()) as Reply;
  } catch {
    return {
      kind: 'offline',
      message: `Couldn't reach Discern at ${API_URL}. Check that the PC server is running and your phone is on the same Wi-Fi.`,
    };
  } finally {
    clearTimeout(timer);
  }
}
