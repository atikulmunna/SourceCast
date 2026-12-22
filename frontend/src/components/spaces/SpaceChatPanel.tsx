"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, MessageSquare, Plus, Send, Trash2 } from "lucide-react";
import api from "@/lib/api";
import { streamChatTurn } from "@/lib/chatSse";
import { cardId } from "@/lib/citations";
import { ChatMessage, ChatSession, getErrorMessage } from "@/lib/types";
import { Answer } from "@/components/evidence/Answer";
import { EvidenceCitation } from "@/components/evidence/EvidenceCitation";
import { SaveInsightButton } from "@/components/insights/SaveInsightButton";

/** A question being answered. It is saved together with its answer at the end. */
interface PendingTurn {
  /** Null until the first question of a new chat has created its session. */
  sessionId: string | null;
  question: string;
  answer: string;
}

interface SpaceChatPanelProps {
  spaceId: string;
  enabled: boolean;
}

export function SpaceChatPanel({ spaceId, enabled }: SpaceChatPanelProps) {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<ChatSession | null>(null);
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState<PendingTurn | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const pendingRef = useRef<HTMLDivElement>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: sessions = [], isLoading: sessionsLoading } = useQuery<ChatSession[]>({
    queryKey: ["chatSessions", spaceId],
    queryFn: async () => {
      const { data } = await api.get<ChatSession[]>("/chat/sessions", {
        params: { space_id: spaceId },
      });
      return data;
    },
  });

  const { data: messages = [], isLoading: messagesLoading } = useQuery<ChatMessage[]>({
    queryKey: ["chatMessages", session?.id],
    queryFn: async () => {
      const { data } = await api.get<ChatMessage[]>(`/chat/sessions/${session?.id}/messages`);
      return data;
    },
    enabled: Boolean(session?.id),
  });

  // Only in its own chat: the user can open another one while it is answered.
  const pendingHere = pending?.sessionId === (session?.id ?? null) ? pending : null;
  const pendingQuestion = pendingHere?.question;
  // Bring a new question to the top of the log, so its answer grows below it.
  useEffect(() => {
    if (pendingQuestion && logRef.current && pendingRef.current) {
      logRef.current.scrollTop = pendingRef.current.offsetTop - logRef.current.offsetTop;
    }
  }, [pendingQuestion]);

  const ask = async (event: FormEvent) => {
    event.preventDefault();
    const trimmedQuestion = question.trim();
    if (!enabled || asking || !trimmedQuestion) return;

    setAsking(true);
    setError(null);
    setPending({ sessionId: session?.id ?? null, question: trimmedQuestion, answer: "" });
    setQuestion("");
    try {
      let activeSession = session;
      if (!activeSession) {
        const { data } = await api.post<ChatSession>("/chat/sessions", {
          space_id: spaceId,
          title: trimmedQuestion.slice(0, 80),
        });
        activeSession = data;
        setSession(data);
        setPending((turn) => turn && { ...turn, sessionId: data.id });
        await queryClient.invalidateQueries({ queryKey: ["chatSessions", spaceId] });
      }

      const messagesKey = ["chatMessages", activeSession.id];
      await streamChatTurn(activeSession.id, trimmedQuestion, (streamEvent) => {
        if (streamEvent.event === "chat.delta") {
          setPending((turn) => turn && { ...turn, answer: turn.answer + streamEvent.content });
        }
        if (streamEvent.event === "chat.completed") {
          queryClient.setQueryData<ChatMessage[]>(messagesKey, (current = []) => [
            ...current,
            streamEvent.user_message,
            streamEvent.assistant_message,
          ]);
          setPending(null);
        }
      });
      await queryClient.invalidateQueries({ queryKey: ["chatSessions", spaceId] });
      await queryClient.invalidateQueries({ queryKey: messagesKey });
    } catch (err) {
      // Nothing was saved, so hand the question back to be asked again.
      setQuestion((current) => current || trimmedQuestion);
      setError(getErrorMessage(err) === "An unexpected error occurred" && err instanceof Error
        ? err.message
        : getErrorMessage(err));
    } finally {
      setPending(null);
      setAsking(false);
    }
  };

  const startNewChat = () => {
    setSession(null);
    setError(null);
  };

  const resumeSession = (nextSession: ChatSession) => {
    setSession(nextSession);
    setError(null);
  };

  const deleteSession = async (sessionId: string) => {
    await api.delete(`/chat/sessions/${sessionId}`);
    if (session?.id === sessionId) {
      startNewChat();
    }
    await queryClient.invalidateQueries({ queryKey: ["chatSessions", spaceId] });
  };

  return (
    <section className="mt-8 border-t pt-8" style={{ borderColor: "var(--border)" }}>
      <div className="flex items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <MessageSquare size={17} style={{ color: "var(--accent)" }} />
          <h2 className="text-sm font-semibold uppercase tracking-wide" style={{ color: "var(--text-muted)" }}>
            Research Chat
          </h2>
        </div>
        <button
          type="button"
          onClick={startNewChat}
          title="Start new chat"
          className="w-8 h-8 rounded-lg flex items-center justify-center hover:opacity-80"
          style={{ border: "1px solid var(--border)", color: "var(--accent)" }}
        >
          <Plus size={15} />
        </button>
      </div>

      <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <aside className="rounded-lg p-3" style={{ background: "var(--bg-card)", border: "1px solid var(--border)" }}>
          {sessionsLoading ? (
            <Loader2 size={16} className="animate-spin" style={{ color: "var(--accent)" }} />
          ) : sessions.length === 0 ? (
            <p className="text-sm" style={{ color: "var(--text-muted)" }}>No saved chats yet.</p>
          ) : (
            <div className="space-y-2">
              {sessions.map((item) => (
                <div
                  key={item.id}
                  className="rounded-lg p-2"
                  style={{
                    background: item.id === session?.id ? "rgba(0,122,255,0.1)" : "var(--bg-secondary)",
                    border: "1px solid var(--border)",
                  }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => resumeSession(item)}
                      className="min-w-0 text-left text-sm font-medium hover:opacity-80"
                    >
                      <span className="block truncate">{item.title}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteSession(item.id)}
                      title="Delete chat"
                      className="w-7 h-7 shrink-0 rounded-lg flex items-center justify-center hover:opacity-80"
                      style={{ color: "var(--accent-rose)", border: "1px solid var(--border)" }}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                  <p className="mt-1 text-[11px]" style={{ color: "var(--text-muted)" }}>
                    {formatDate(item.updated_at)}
                  </p>
                </div>
              ))}
            </div>
          )}
        </aside>

        <div className="rounded-lg overflow-hidden" style={{ background: "var(--bg-card)", border: "1px solid var(--border)" }}>
          <div ref={logRef} className="min-h-48 max-h-[520px] overflow-y-auto p-4 space-y-4">
            {messagesLoading && session && !pendingHere ? (
              <div className="flex items-center gap-2 text-sm" style={{ color: "var(--text-muted)" }}>
                <Loader2 size={15} className="animate-spin" />
                Loading chat history
              </div>
            ) : messages.length === 0 && !pendingHere ? (
              <p className="text-sm" style={{ color: "var(--text-muted)" }}>
                {enabled
                  ? "Ask a question across the indexed sources in this space."
                  : "Add and index a source before starting a research chat."}
              </p>
            ) : (
              messages.map((message) => <ChatBubble key={message.id} message={message} spaceId={spaceId} />)
            )}
            {pendingHere && (
              <div ref={pendingRef} className="flex justify-end">
                <p className="max-w-xl rounded-lg px-3 py-2 text-sm leading-relaxed" style={{ background: "rgba(0,122,255,0.1)" }}>
                  {pendingHere.question}
                </p>
              </div>
            )}
            {pendingHere?.answer && (
              <div className="max-w-3xl" aria-live="polite" aria-busy="true">
                <Answer text={pendingHere.answer} />
              </div>
            )}
            {pendingHere && !pendingHere.answer && (
              <div className="flex items-center gap-2 text-sm" style={{ color: "var(--text-muted)" }}>
                <Loader2 size={15} className="animate-spin" />
                Searching indexed evidence
              </div>
            )}
          </div>

          <form onSubmit={ask} className="flex gap-2 p-3 border-t" style={{ borderColor: "var(--border)" }}>
            <input
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              disabled={!enabled || asking}
              placeholder={enabled ? "Ask across this space..." : "Index a source to start chatting"}
              className="min-w-0 flex-1 rounded-lg px-3 py-2 text-sm outline-none disabled:opacity-50"
              style={{
                background: "var(--bg-secondary)",
                border: "1px solid var(--border)",
                color: "var(--text-primary)",
              }}
            />
            <button
              type="submit"
              disabled={!enabled || asking || !question.trim()}
              title="Send question"
              className="w-10 h-10 rounded-lg flex items-center justify-center disabled:opacity-40"
              style={{ background: "var(--accent)", color: "#fff" }}
            >
              {asking ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
            </button>
          </form>
        </div>
      </div>

      {error && <p className="text-sm mt-3" style={{ color: "var(--accent-rose)" }}>{error}</p>}
    </section>
  );
}

function ChatBubble({ message, spaceId }: { message: ChatMessage; spaceId: string }) {
  const isUser = message.role === "user";
  return (
    <div className={isUser ? "flex justify-end" : "max-w-3xl"}>
      <div
        className={isUser ? "rounded-lg px-3 py-2 max-w-xl" : ""}
        style={isUser ? { background: "rgba(0,122,255,0.1)" } : undefined}
      >
        <div className="flex items-start gap-2">
          {isUser ? (
            <p className="text-sm leading-relaxed flex-1 whitespace-pre-wrap">{message.content}</p>
          ) : (
            <div className="min-w-0 flex-1">
              <Answer text={message.content} id={message.id} cards={message.evidence.length} />
            </div>
          )}
          {!isUser && <SaveInsightButton spaceId={spaceId} content={message.content} title="Chat answer" />}
        </div>
        {message.evidence.length > 0 && (
          <div className="mt-3 grid gap-2">
            {message.evidence.map((item, index) => (
              <div
                key={item.id}
                id={cardId(message.id, index + 1)}
                className="scroll-m-3 rounded-lg p-3"
                style={{ background: "var(--bg-secondary)", border: "1px solid var(--border)" }}
              >
                <EvidenceCitation item={item} number={index + 1} />
                {item.source_title && <p className="text-xs font-medium mb-1">{item.source_title}</p>}
                <div className="flex items-start gap-2">
                  <p className="text-xs leading-relaxed flex-1" style={{ color: "var(--text-secondary)" }}>{item.excerpt}</p>
                  <SaveInsightButton
                    spaceId={spaceId}
                    content={item.excerpt}
                    title={item.source_title}
                    sourceId={item.source_id}
                    evidenceItemId={item.id}
                  />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}
