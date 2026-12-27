import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { api } from "@/lib/api";
import { streamChat } from "@/lib/chatStream";
import type { Message, TokenUsage } from "@/lib/types";

export interface ChatState {
  messages: Message[];
  streaming: boolean;
  usage: TokenUsage | null;
  latencyMs: number | null;
  error: string | null;
  toolStatus: { name: string; query: string } | null;
}

let localCounter = 0;
const localId = () => `local-${Date.now()}-${localCounter++}`;

// Typewriter pacing for the reveal buffer below: tokens can arrive from the
// backend in bursts (a fast provider may hand back a whole paragraph in one
// SSE frame), but we still want a steady per-character typing feel. Revealing
// a fraction of whatever is buffered — rather than a fixed count — means
// small bursts trickle out character-by-character while large backlogs
// self-accelerate instead of leaving the UI "typing" for tens of seconds
// after the network side already finished.
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
const TYPING_TICK_MS = 20;
const TYPING_REVEAL_FRACTION = 0.12;

export function useChat(
  conversationId: string | null,
  initialMessages: Message[],
  onConversationCreated: (id: string) => void,
) {
  const qc = useQueryClient();
  const [messages, setMessages] = useState<Message[]>(initialMessages);
  const [streaming, setStreaming] = useState(false);
  const [usage, setUsage] = useState<TokenUsage | null>(null);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toolStatus, setToolStatus] = useState<{ name: string; query: string } | null>(null);
  const cancelRef = useRef<(() => void) | null>(null);
  const startRef = useRef<number>(0);
  // The locally-generated id of the user message currently in flight, so it
  // can be swapped for the real persisted id once `onStart` reports it —
  // needed so a message can be edited again right after sending it, without
  // waiting for a conversation refetch.
  const pendingUserLocalIdRef = useRef<string | null>(null);
  // The backend-assigned id of the request currently streaming — needed so
  // Stop can tell the backend to cancel *that specific* job directly,
  // rather than only relying on it inferring cancellation from the SSE
  // connection dropping (which can lag well behind a fast provider's own
  // generation speed).
  const currentRequestIdRef = useRef<string | null>(null);

  // Reveal buffer: tokens land here as they arrive over SSE and a timer
  // drains them onto the screen at typing pace. Being plain refs owned by
  // this hook instance (never module-level), the buffer is implicitly scoped
  // to one conversation in one browser tab — nothing here is shared across
  // users or even across tabs of the same user.
  const pendingRef = useRef("");
  const networkDoneRef = useRef(false);
  const typingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // Mirrors `toolStatus` for the onToken closure below — avoids a stale
  // read of state from inside a callback created once per `send()` call.
  const toolStatusRef = useRef<{ name: string; query: string } | null>(null);

  const appendToLastAssistant = useCallback((text: string) => {
    if (!text) return;
    setMessages((prev) => {
      const next = [...prev];
      const last = next[next.length - 1];
      if (last && last.role === "assistant") next[next.length - 1] = { ...last, content: last.content + text };
      return next;
    });
  }, []);

  const stopTypingLoop = useCallback(() => {
    if (typingTimerRef.current) {
      clearInterval(typingTimerRef.current);
      typingTimerRef.current = null;
    }
  }, []);

  // Only flips `streaming` off once both the network stream has finished AND
  // every buffered character has been typed out — so the composer stays
  // disabled for the full "typing" duration, not just the network duration.
  const maybeFinish = useCallback(() => {
    if (pendingRef.current.length === 0 && networkDoneRef.current) {
      stopTypingLoop();
      setStreaming(false);
      setLatencyMs(performance.now() - startRef.current);
    }
  }, [stopTypingLoop]);

  const ensureTypingLoop = useCallback(() => {
    if (typingTimerRef.current) return;
    typingTimerRef.current = setInterval(() => {
      if (pendingRef.current.length === 0) {
        maybeFinish();
        return;
      }
      const revealCount = Math.max(1, Math.ceil(pendingRef.current.length * TYPING_REVEAL_FRACTION));
      const chunk = pendingRef.current.slice(0, revealCount);
      pendingRef.current = pendingRef.current.slice(revealCount);
      appendToLastAssistant(chunk);
      if (pendingRef.current.length === 0) maybeFinish();
    }, TYPING_TICK_MS);
  }, [appendToLastAssistant, maybeFinish]);

  // The conversation id our local state currently takes precedence over a
  // background refetch for. Set whenever we start (or just finished) sending
  // into a conversation; cleared the moment the user navigates to a
  // different one. Guards two races, both against `initialMessages`:
  //  1. Mid-stream: sending on a brand-new chat navigates to the newly
  //     created id, and the "GET conversation" query can resolve while
  //     tokens are still arriving.
  //  2. Just-finished: that same query can also resolve *after* streaming
  //     already flipped to false (a slow request, or the stream ending very
  //     quickly on an error) — for a brand-new conversation this snapshot is
  //     often incomplete (e.g. the assistant turn isn't persisted at all if
  //     the call failed before any tokens arrived), and without this guard
  //     it would silently wipe the error message and the empty assistant
  //     bubble the user just saw, leaving the screen looking like nothing
  //     happened at all.
  // Either way, once this ref matches `conversationId`, `initialMessages`
  // updates for that same id are ignored until the user navigates away.
  const trustLocalForRef = useRef<string | null>(null);

  useEffect(() => {
    if (streaming) return;
    if (conversationId !== null && conversationId === trustLocalForRef.current) return;
    trustLocalForRef.current = null;
    setMessages(initialMessages);
    setUsage(null);
    setLatencyMs(null);
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId, initialMessages]);

  const send = useCallback(
    (text: string, model: string | null, editMessageId?: string) => {
      if (streaming || !text.trim()) return;
      setError(null);
      setUsage(null);
      setLatencyMs(null);
      setToolStatus(null);
      toolStatusRef.current = null;
      pendingRef.current = "";
      networkDoneRef.current = false;
      currentRequestIdRef.current = null;
      if (conversationId) trustLocalForRef.current = conversationId;

      const userMsg: Message = { id: localId(), role: "user", content: text, created_at: new Date().toISOString() };
      const assistantMsg: Message = { id: localId(), role: "assistant", content: "", created_at: new Date().toISOString() };
      pendingUserLocalIdRef.current = userMsg.id;
      setMessages((prev) => {
        // Editing replaces the target message and discards everything
        // after it (the model's old reply no longer corresponds to what
        // was actually asked), matching what the backend does server-side.
        const base = editMessageId
          ? prev.slice(0, Math.max(0, prev.findIndex((m) => m.id === editMessageId)))
          : prev;
        return [...base, userMsg, assistantMsg];
      });
      setStreaming(true);
      startRef.current = performance.now();

      cancelRef.current = streamChat(
        { message: text, conversation_id: conversationId, model, edit_message_id: editMessageId ?? null },
        {
          onStart: (data) => {
            currentRequestIdRef.current = data.request_id;
            if (!conversationId) {
              trustLocalForRef.current = data.conversation_id;
              onConversationCreated(data.conversation_id);
            }
            const localUserId = pendingUserLocalIdRef.current;
            if (localUserId && data.user_message_id) {
              setMessages((prev) =>
                prev.map((m) => (m.id === localUserId ? { ...m, id: data.user_message_id } : m)),
              );
            }
          },
          onToken: (token) => {
            if (toolStatusRef.current) setToolStatus(null);
            pendingRef.current += token;
            ensureTypingLoop();
          },
          onToolCall: (data) => {
            toolStatusRef.current = data;
            setToolStatus(data);
          },
          onUsage: (u) => setUsage(u),
          onDone: () => {
            networkDoneRef.current = true;
            cancelRef.current = null;
            qc.invalidateQueries({ queryKey: ["conversations"] });
            maybeFinish();
          },
          onError: (message) => {
            stopTypingLoop();
            pendingRef.current = "";
            networkDoneRef.current = true;
            toolStatusRef.current = null;
            setToolStatus(null);
            setError(message);
            setStreaming(false);
            cancelRef.current = null;
          },
        },
      );
    },
    [conversationId, streaming, onConversationCreated, qc, ensureTypingLoop, maybeFinish, stopTypingLoop],
  );

  // Shared by sendImage/sendImageSearch below: both are non-streaming,
  // request/response round trips that persist a user+assistant turn
  // server-side and just need the result dropped into local state — unlike
  // `send`, there's no SSE relay or typing animation involved.
  const runImageAction = useCallback(
    async (
      text: string,
      call: (conversationId: string | null) => Promise<{
        conversation_id: string;
        user_message: Message;
        assistant_message: Message;
      }>,
      failureMessage: string,
    ) => {
      if (streaming || !text.trim()) return;
      setError(null);
      setUsage(null);
      setLatencyMs(null);
      if (conversationId) trustLocalForRef.current = conversationId;

      const userMsg: Message = { id: localId(), role: "user", content: text, created_at: new Date().toISOString() };
      setMessages((prev) => [...prev, userMsg]);
      setStreaming(true);
      startRef.current = performance.now();

      try {
        const result = await call(conversationId);
        if (!conversationId) {
          trustLocalForRef.current = result.conversation_id;
          onConversationCreated(result.conversation_id);
        }
        setMessages((prev) => [
          ...prev.map((m) => (m.id === userMsg.id ? result.user_message : m)),
          result.assistant_message,
        ]);
        qc.invalidateQueries({ queryKey: ["conversations"] });
      } catch (err) {
        const message = axios.isAxiosError(err) ? err.response?.data?.detail ?? err.message : failureMessage;
        setError(message);
      } finally {
        setStreaming(false);
        setLatencyMs(performance.now() - startRef.current);
      }
    },
    [streaming, conversationId, onConversationCreated, qc],
  );

  const sendImage = useCallback(
    (prompt: string) => runImageAction(prompt, (cid) => api.generateImage(prompt, cid), "Image generation failed"),
    [runImageAction],
  );

  const sendImageSearch = useCallback(
    (query: string) => runImageAction(query, (cid) => api.searchImage(query, cid), "Image search failed"),
    [runImageAction],
  );

  const uploadImage = useCallback(
    (file: File) => {
      // Checked here too: the proxy rejects a much larger file without a readable message.
      if (file.size > MAX_UPLOAD_BYTES) {
        setError("That picture is over 5\u00a0MB. Upload a smaller one.");
        return;
      }
      runImageAction("Uploading picture…", (cid) => api.uploadImage(file, cid), "Picture upload failed");
    },
    [runImageAction],
  );

  const cancel = useCallback(() => {
    // Tell the backend directly, first — don't wait on it, and don't rely
    // solely on it inferring cancellation from the connection dropping
    // below, which can lag well behind a fast provider's own generation
    // speed and let most of the response finish (and get persisted)
    // before the implicit path ever catches up.
    const requestId = currentRequestIdRef.current;
    if (requestId) api.cancelChat(requestId).catch(() => {});
    cancelRef.current?.();
    cancelRef.current = null;
    stopTypingLoop();
    // Flush whatever was already buffered but not yet "typed" — it did
    // arrive, cancelling just means no more will.
    appendToLastAssistant(pendingRef.current);
    pendingRef.current = "";
    networkDoneRef.current = true;
    toolStatusRef.current = null;
    setToolStatus(null);
    setStreaming(false);
    setLatencyMs(performance.now() - startRef.current);
  }, [stopTypingLoop, appendToLastAssistant]);

  // Abort any in-flight stream and stop the typing timer on unmount.
  useEffect(() => () => {
    cancelRef.current?.();
    stopTypingLoop();
  }, [stopTypingLoop]);

  return {
    messages,
    streaming,
    usage,
    latencyMs,
    error,
    toolStatus,
    send,
    sendImage,
    sendImageSearch,
    uploadImage,
    cancel,
  } as ChatState & {
    send: (text: string, model: string | null, editMessageId?: string) => void;
    sendImage: (prompt: string) => Promise<void>;
    sendImageSearch: (query: string) => Promise<void>;
    uploadImage: (file: File) => void;
    cancel: () => void;
  };
}
