import { refreshAccessToken } from "./api";
import { apiPath } from "./apiBase";
import { parseSseBuffer } from "./sse";
import { ChatMessage } from "./types";

export interface ChatStartedEvent {
  event: "chat.started";
  session_id: string;
}

export interface ChatDeltaEvent {
  event: "chat.delta";
  session_id: string;
  content: string;
}

export interface ChatCompletedEvent {
  event: "chat.completed";
  session_id: string;
  user_message: ChatMessage;
  assistant_message: ChatMessage;
  insufficient_evidence: boolean;
}

export interface ChatErrorEvent {
  event: "chat.error";
  session_id: string;
  message: string;
}

/** What callers see; a chat.error is thrown instead. Deltas add to each other. */
export type ChatStreamEvent =
  | ChatStartedEvent
  | ChatDeltaEvent
  | ChatCompletedEvent;

/** The API's own message for a refused request, such as a rate limit. */
async function refusalMessage(response: Response) {
  const body: unknown = await response.json().catch(() => null);
  const detail = body && typeof body === "object" && "detail" in body ? body.detail : null;
  return typeof detail === "string" ? detail : `Chat stream failed with status ${response.status}`;
}

function postQuestion(sessionId: string, question: string, signal?: AbortSignal) {
  const token =
    typeof window !== "undefined"
      ? window.__sourcecast_access_token
      : undefined;
  return fetch(apiPath(`/api/v1/chat/sessions/${sessionId}/ask`), {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ question }),
    signal,
  });
}

export async function streamChatTurn(
  sessionId: string,
  question: string,
  onEvent: (event: ChatStreamEvent) => void,
  signal?: AbortSignal
) {
  let response = await postQuestion(sessionId, question, signal);

  // fetch bypasses the axios interceptor, so refresh an expired access token
  // here. Retrying is safe: a 401 is rejected before the question is saved.
  if (response.status === 401) {
    await refreshAccessToken();
    response = await postQuestion(sessionId, question, signal);
  }

  if (!response.ok || !response.body) {
    throw new Error(await refusalMessage(response));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let completed = false;

  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const parsed = parseSseBuffer(buffer);
    buffer = parsed.remainder;

    for (const message of parsed.messages) {
      if (typeof message.data === "object" && message.data !== null) {
        const event = message.data as ChatStreamEvent | ChatErrorEvent;
        if (event.event === "chat.error") throw new Error(event.message);
        completed ||= event.event === "chat.completed";
        onEvent(event);
      }
    }

    if (done) break;
  }
  if (!completed) throw new Error("The answer was cut off. Please ask again.");
}
