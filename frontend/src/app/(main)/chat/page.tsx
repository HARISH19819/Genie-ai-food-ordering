"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  CloudSun,
  Loader2,
  MessageSquarePlus,
  Mic,
  MicOff,
  Package,
  Send,
  ShoppingBag,
  Sparkles,
  Trash2,
  Volume2,
  VolumeX,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { MarkdownText } from "@/components/chat/MarkdownText";
import { chatApi, orderApi, profileApi } from "@/lib/api/client";
import { consumeSSEStream } from "@/lib/streaming/sse";
import { emitSync, useAutoSync } from "@/lib/utils/liveSync";
import { formatDateTime } from "@/lib/utils/format";
import { getTimeOfDaySuggestions } from "@/lib/utils/suggestions";
import type {
  CheckoutState,
  ConversationSummary,
  OrderMemoryResponse,
  OrderResponse,
  ToolActivityItem,
  WeatherSuggestion,
} from "@/types/api";

interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  onresult: ((ev: {
    resultIndex: number;
    results: ArrayLike<{
      isFinal?: boolean;
      [index: number]: { transcript: string };
    }>;
  }) => void) | null;
  onerror: ((ev: { error?: string }) => void) | null;
  onend: (() => void) | null;
}

type SpeechRecognitionCtor = new () => BrowserSpeechRecognition;

interface LocalMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_activity: ToolActivityItem[];
  interrupted?: boolean;
}

interface ActiveTool {
  tool_name: string;
  summary: string;
}

function speakText(text: string, lang: "en-IN" | "hi-IN") {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const cleaned = text.replace(/[*_`#]/g, "").slice(0, 600);
    const utterance = new SpeechSynthesisUtterance(cleaned);
    utterance.lang = lang;
    utterance.rate = 1.0;
    const voices = window.speechSynthesis.getVoices();
    const match =
      voices.find((v) => v.lang.toLowerCase() === lang.toLowerCase()) ||
      voices.find((v) => v.lang.toLowerCase().startsWith(lang.slice(0, 2)));
    if (match) utterance.voice = match;
    window.speechSynthesis.speak(utterance);
  } catch {
    // Non-fatal browser speech error.
  }
}

export default function ChatPage() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [memory, setMemory] = useState<OrderMemoryResponse | null>(null);
  const [weather, setWeather] = useState<WeatherSuggestion | null>(null);
  const [activeOrder, setActiveOrder] = useState<OrderResponse | null>(null);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [voiceLang, setVoiceLang] = useState<"en-IN" | "hi-IN">("en-IN");
  const [listening, setListening] = useState(false);
  const [timeContext] = useState(() => getTimeOfDaySuggestions());
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [checkoutState, setCheckoutState] = useState<CheckoutState>("DISCOVERY");
  const [requiresHighValue, setRequiresHighValue] = useState(false);

  const [messages, setMessages] = useState<LocalMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [activeTools, setActiveTools] = useState<ActiveTool[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);

  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const loadConversations = useCallback(async () => {
    setLoadingList(true);
    try {
      const res = await chatApi.listConversations(1, 30);
      setConversations(res.items);
    } catch {
      // Non-fatal on initial load
    } finally {
      setLoadingList(false);
    }
  }, []);

  const loadLiveContext = useCallback(async () => {
    try {
      const [memRes, ordersRes, weatherRes] = await Promise.allSettled([
        profileApi.memory(),
        orderApi.list({ page: 1, page_size: 5, sort: "newest" }),
        profileApi.weather(),
      ]);
      if (memRes.status === "fulfilled") setMemory(memRes.value);
      if (weatherRes.status === "fulfilled" && weatherRes.value) setWeather(weatherRes.value);
      if (ordersRes.status === "fulfilled") {
        const live = ordersRes.value.items.find(
          (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED",
        );
        setActiveOrder(live ?? null);
      }
    } catch {
      // Non-fatal side panels.
    }
  }, []);

  useEffect(() => {
    void loadConversations();
    void loadLiveContext();
    return () => {
      abortRef.current?.abort();
      recognitionRef.current?.stop();
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, [loadConversations, loadLiveContext]);

  // G3: live order tracking pushed inside chat (visibility-aware 30s poll while active order exists).
  useAutoSync(
    ["orders"],
    () => {
      void loadLiveContext();
    },
    { pollIntervalMs: activeOrder ? 30_000 : undefined, focusCooldownMs: 10_000 },
  );

  function toggleVoiceInput() {
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const w = window as unknown as {
      SpeechRecognition?: SpeechRecognitionCtor;
      webkitSpeechRecognition?: SpeechRecognitionCtor;
    };
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Ctor) {
      setError("Voice input is not supported in this browser. Try Google Chrome or Microsoft Edge.");
      return;
    }
    setError(null);
    const baseInput = input.trim();
    const rec = new Ctor();
    rec.lang = voiceLang;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.onresult = (ev) => {
      let finalText = "";
      let interimText = "";
      for (let i = 0; i < ev.results.length; i += 1) {
        const res = ev.results[i];
        const chunk = res?.[0]?.transcript || "";
        if (res?.isFinal) {
          finalText += chunk;
        } else {
          interimText += chunk;
        }
      }
      const spoken = `${finalText}${interimText}`.trim();
      if (spoken) {
        setInput(baseInput ? `${baseInput} ${spoken}` : spoken);
      }
    };
    rec.onerror = (ev) => {
      setListening(false);
      const code = ev?.error || "";
      if (code === "not-allowed" || code === "service-not-allowed") {
        setError("Microphone access was blocked. Allow microphone permission in your browser site settings and try again.");
      } else if (code === "audio-capture") {
        setError("No microphone was detected. Please connect a microphone and try again.");
      } else if (code === "no-speech") {
        setError("No speech detected. Click the mic button and speak clearly.");
      } else if (code === "network") {
        setError("Browser speech service is unavailable right now. Check your connection or try Chrome/Edge.");
      } else if (code && code !== "aborted") {
        setError(`Voice input stopped (${code}). Please try again.`);
      }
    };
    rec.onend = () => {
      setListening(false);
    };
    recognitionRef.current = rec;
    setListening(true);
    try {
      rec.start();
    } catch {
      setListening(false);
      setError("Unable to start voice recognition. Please allow microphone access and try again.");
    }
  }

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, activeTools, streaming]);

  async function openConversation(id: string) {
    setError(null);
    abortRef.current?.abort();
    try {
      const detail = await chatApi.getConversation(id);
      setActiveConvId(detail.id);
      setCheckoutState(detail.checkout_state);
      setRequiresHighValue(detail.pending_requires_high_value_confirm);
      setMessages(
        detail.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          tool_activity: m.tool_activity || [],
        })),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load conversation.");
    }
  }

  function startNewConversation() {
    abortRef.current?.abort();
    setActiveConvId(null);
    setMessages([]);
    setCheckoutState("DISCOVERY");
    setRequiresHighValue(false);
    setActiveTools([]);
    setError(null);
  }

  async function handleDeleteConversation(id: string, e: React.MouseEvent) {
    e.stopPropagation();
    try {
      await chatApi.deleteConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (activeConvId === id) {
        startNewConversation();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to archive conversation.");
    }
  }

  async function sendMessage(rawText: string) {
    const text = rawText.trim();
    if (!text || streaming) return;

    setError(null);
    setInput("");
    setStreaming(true);
    setActiveTools([]);

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now()}`;

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: text, tool_activity: [] },
      { id: assistantMsgId, role: "assistant", content: "", tool_activity: [] },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const response = await chatApi.streamChat(
        { conversation_id: activeConvId, message: text },
        controller.signal,
      );

      if (!response.ok) {
        const errBody = await response.json().catch(() => null);
        throw new Error(
          errBody?.message || `Streaming request failed (${response.status}).`,
        );
      }

      await consumeSSEStream(response, (evt) => {
        if (evt.event === "conversation_started") {
          const cid = evt.data.conversation_id;
          if (typeof cid === "string") setActiveConvId(cid);
          const cs = evt.data.checkout_state;
          if (typeof cs === "string") setCheckoutState(cs as CheckoutState);
        } else if (evt.event === "tool_started") {
          const toolName = String(evt.data.tool_name || "tool");
          const summary = String(evt.data.summary || `Running ${toolName}...`);
          setActiveTools((prev) => [...prev, { tool_name: toolName, summary }]);
        } else if (evt.event === "tool_completed") {
          const item = evt.data as unknown as ToolActivityItem;
          setActiveTools((prev) => prev.filter((t) => t.tool_name !== item.tool_name));
          if (
            ["add_to_cart", "place_order"].includes(item.tool_name) &&
            item.status === "success"
          ) {
            emitSync("cart");
          }
          if (
            ["place_order", "cancel_order"].includes(item.tool_name) &&
            item.status === "success"
          ) {
            emitSync("orders");
          }
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? { ...m, tool_activity: [...m.tool_activity, item] }
                : m,
            ),
          );
        } else if (evt.event === "assistant_delta") {
          const delta = String(evt.data.delta || "");
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId ? { ...m, content: m.content + delta } : m,
            ),
          );
        } else if (evt.event === "assistant_message") {
          const full = String(evt.data.response || "");
          const cs = evt.data.checkout_state;
          if (typeof cs === "string") setCheckoutState(cs as CheckoutState);
          if (typeof evt.data.requires_high_value_confirm === "boolean") {
            setRequiresHighValue(evt.data.requires_high_value_confirm);
          }
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId ? { ...m, content: full || m.content } : m,
            ),
          );
          if (voiceEnabled && full) {
            speakText(full, voiceLang);
          }
        } else if (evt.event === "error") {
          const msg = String(evt.data.message || "An error occurred while chatting with Genie.");
          setError(msg);
          setMessages((prev) =>
            prev.flatMap((m) => {
              if (m.id !== assistantMsgId || m.content) return [m];
              if (m.tool_activity.length > 0) return [{ ...m, interrupted: true }];
              return [];
            }),
          );
        }
      });

      void loadConversations();
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        const msg = err instanceof Error ? err.message : "Chat stream interrupted.";
        setError(msg);
        setMessages((prev) =>
          prev.flatMap((m) => {
            if (m.id !== assistantMsgId || m.content) return [m];
            if (m.tool_activity.length > 0) return [{ ...m, interrupted: true }];
            return [];
          }),
        );
      }
    } finally {
      setActiveTools([]);
      setStreaming(false);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void sendMessage(input);
    }
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
      {/* Conversation Sidebar */}
      <Card className="flex flex-col p-4 lg:h-[calc(100vh-8.5rem)]">
        <Button onClick={startNewConversation} className="w-full" size="sm">
          <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
          New chat
        </Button>

        <div className="mt-4 flex-1 space-y-1 overflow-y-auto">
          <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
            History
          </p>
          {loadingList ? (
            <div className="space-y-2 p-2">
              <div className="h-8 animate-pulse rounded-lg bg-stone-100" />
              <div className="h-8 animate-pulse rounded-lg bg-stone-100" />
            </div>
          ) : conversations.length === 0 ? (
            <p className="px-2 py-4 text-xs text-zinc-400">No conversations yet.</p>
          ) : (
            conversations.map((c) => (
              <div
                key={c.id}
                role="button"
                tabIndex={0}
                onClick={() => openConversation(c.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void openConversation(c.id);
                }}
                className={`group flex items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-left text-xs transition-colors cursor-pointer ${
                  activeConvId === c.id
                    ? "bg-orange-50 text-orange-800 font-medium"
                    : "text-zinc-600 hover:bg-stone-100"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate">{c.title || "Untitled conversation"}</p>
                  <p className="text-[10px] text-zinc-400">{formatDateTime(c.updated_at)}</p>
                </div>
                <button
                  type="button"
                  onClick={(e) => handleDeleteConversation(c.id, e)}
                  className="rounded-md p-1 text-zinc-400 opacity-0 transition-opacity hover:bg-red-50 hover:text-red-600 group-hover:opacity-100 cursor-pointer"
                  aria-label="Archive conversation"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))
          )}
        </div>
      </Card>

      {/* Main Chat Panel */}
      <Card className="flex flex-col overflow-hidden lg:h-[calc(100vh-8.5rem)]">
        {/* Chat Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-orange-600 text-white">
              <Sparkles className="h-4 w-4" aria-hidden="true" />
            </span>
            <div>
              <h1 className="font-display text-sm font-bold text-zinc-900">Genie AI Assistant</h1>
              <p className="text-[11px] text-zinc-500">
                Real MCP tool orchestration · Streaming SSE
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Badge
              variant={checkoutState === "AWAITING_CONFIRMATION" ? "warning" : "neutral"}
            >
              {checkoutState.replace(/_/g, " ")}
            </Badge>
            {requiresHighValue && <Badge variant="danger">&gt; ₹2,000 confirm req.</Badge>}
            <button
              type="button"
              onClick={() => {
                setVoiceEnabled((v) => {
                  const next = !v;
                  if (!next && typeof window !== "undefined" && "speechSynthesis" in window) {
                    window.speechSynthesis.cancel();
                  }
                  return next;
                });
              }}
              aria-label={voiceEnabled ? "Mute voice replies" : "Read replies aloud"}
              title={voiceEnabled ? "Mute voice replies" : "Read replies aloud"}
              className={`inline-flex h-8 w-8 items-center justify-center rounded-xl border transition-colors cursor-pointer ${
                voiceEnabled
                  ? "border-orange-300 bg-orange-50 text-orange-700"
                  : "border-stone-200 bg-white text-zinc-500 hover:bg-stone-50"
              }`}
            >
              {voiceEnabled ? (
                <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <VolumeX className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </button>
            <Link href="/cart">
              <Button variant="outline" size="sm">
                <ShoppingBag className="h-3.5 w-3.5" aria-hidden="true" />
                Cart
              </Button>
            </Link>
          </div>
        </div>

        {/* G3: Live active order tracking pushed directly into Chat */}
        {activeOrder && (
          <Link
            href="/orders"
            className="flex flex-wrap items-center justify-between gap-2 border-b border-emerald-200/70 bg-emerald-50/70 px-5 py-2 text-xs text-emerald-900 transition-colors hover:bg-emerald-50"
          >
            <span className="inline-flex items-center gap-2 font-medium">
              <Package className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
              <span>
                Live order <strong>{activeOrder.order_number}</strong> · {activeOrder.restaurant_name}
              </span>
            </span>
            <span className="inline-flex items-center gap-2">
              <Badge variant="success">{activeOrder.status.replace(/_/g, " ")}</Badge>
              <span className="inline-flex items-center gap-1 text-emerald-700">
                <Clock className="h-3 w-3" aria-hidden="true" />
                {activeOrder.eta_minutes} min est.
              </span>
            </span>
          </Link>
        )}

        {/* Messages */}
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5">
          {messages.length === 0 && (
            <div className="mx-auto flex max-w-lg flex-col items-center justify-center py-10 text-center space-y-5">
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-orange-50 text-orange-600">
                <Sparkles className="h-7 w-7" aria-hidden="true" />
              </div>
              <div className="space-y-1.5">
                <h2 className="font-display text-xl font-bold text-zinc-900">
                  How can I help you eat well today?
                </h2>
                <p className="text-sm text-zinc-500">
                  Ask for restaurants, check allergen safety, build your cart, or preview an order.
                  I will always ask before placing an order.
                </p>
              </div>
              <div className="space-y-2 w-full">
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <p className="inline-flex items-center gap-1.5 rounded-full bg-orange-50 px-3 py-1 text-[11px] font-medium text-orange-700">
                    <Clock className="h-3 w-3" aria-hidden="true" />
                    {timeContext.label}
                  </p>
                  {weather && (
                    <button
                      type="button"
                      onClick={() => sendMessage(weather.prompt)}
                      className="inline-flex items-center gap-1.5 rounded-full border border-sky-200 bg-sky-50 px-3 py-1 text-[11px] font-medium text-sky-800 hover:bg-sky-100 cursor-pointer"
                    >
                      <CloudSun className="h-3 w-3" aria-hidden="true" />
                      {weather.city} {weather.temperature_c}°C · {weather.condition}
                    </button>
                  )}
                </div>
                {memory?.usual_suggestion && (
                  <button
                    type="button"
                    onClick={() => sendMessage(memory.usual_suggestion!)}
                    className="w-full rounded-xl border border-orange-200 bg-orange-50/60 px-3.5 py-2.5 text-left text-xs font-semibold text-orange-800 transition-colors hover:bg-orange-100 cursor-pointer"
                  >
                    ★ Your usual: {memory.usual_suggestion}
                  </button>
                )}
              </div>
              <div className="grid w-full gap-2 sm:grid-cols-2">
                {timeContext.suggestions.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => sendMessage(s)}
                    className="rounded-xl border border-stone-200 bg-white px-3.5 py-2.5 text-left text-xs font-medium text-zinc-700 transition-colors hover:border-orange-300 hover:bg-orange-50 cursor-pointer"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
            >
              {/* Tool Activity Chips */}
              {msg.role === "assistant" && msg.tool_activity.length > 0 && (
                <div className="mb-1.5 flex max-w-[85%] flex-wrap gap-1.5">
                  {msg.tool_activity.map((act, idx) => (
                    <span
                      key={`${act.tool_name}-${idx}`}
                      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                        act.status === "success"
                          ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                          : "border-amber-200 bg-amber-50 text-amber-800"
                      }`}
                    >
                      {act.status === "success" ? (
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <XCircle className="h-3 w-3" aria-hidden="true" />
                      )}
                      <span>{act.summary}</span>
                    </span>
                  ))}
                </div>
              )}

              {(msg.content || !msg.interrupted) && (
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                    msg.role === "user"
                      ? "whitespace-pre-wrap bg-zinc-900 text-white"
                      : "border border-stone-200 bg-stone-50/70 text-zinc-800"
                  }`}
                >
                  {msg.content ? (
                    msg.role === "assistant" ? (
                      <MarkdownText content={msg.content} />
                    ) : (
                      msg.content
                    )
                  ) : (
                    <span className="inline-flex items-center gap-2 text-zinc-400">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                      Thinking...
                    </span>
                  )}
                </div>
              )}
            </div>
          ))}

          {/* Live active tools from real tool_started SSE events */}
          {activeTools.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {activeTools.map((t, i) => (
                <span
                  key={`${t.tool_name}-${i}`}
                  className="inline-flex items-center gap-1.5 rounded-full border border-orange-200 bg-orange-50 px-3 py-1 text-xs font-medium text-orange-700"
                >
                  <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                  {t.summary}...
                </span>
              ))}
            </div>
          )}

          <div ref={bottomRef} />
        </div>

        {/* Error banner */}
        {error && (
          <div
            role="alert"
            className="mx-5 mb-2 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs text-red-700"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {/* Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void sendMessage(input);
          }}
          className="border-t border-stone-200 bg-white p-4"
        >
          <div className="flex items-end gap-2.5">
            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                onClick={toggleVoiceInput}
                disabled={streaming}
                aria-label={listening ? "Stop voice input" : "Start voice ordering"}
                title={
                  listening
                    ? "Listening… click to stop"
                    : voiceLang === "hi-IN"
                      ? "Voice ordering (Hindi / हिन्दी)"
                      : "Voice ordering (English - India)"
                }
                className={`inline-flex h-12 w-11 shrink-0 items-center justify-center rounded-xl border transition-colors cursor-pointer disabled:opacity-50 ${
                  listening
                    ? "border-red-300 bg-red-50 text-red-600 animate-pulse"
                    : "border-stone-200 bg-white text-zinc-600 hover:bg-stone-50"
                }`}
              >
                {listening ? (
                  <MicOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Mic className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
              <button
                type="button"
                onClick={() => {
                  if (listening) {
                    recognitionRef.current?.stop();
                    setListening(false);
                  }
                  setVoiceLang((prev) => (prev === "en-IN" ? "hi-IN" : "en-IN"));
                }}
                disabled={streaming}
                aria-label={
                  voiceLang === "en-IN"
                    ? "Switch voice language to Hindi"
                    : "Switch voice language to English"
                }
                title={
                  voiceLang === "en-IN"
                    ? "Voice language: English (click for Hindi / हिन्दी)"
                    : "Voice language: Hindi / हिन्दी (click for English)"
                }
                className={`inline-flex h-12 px-2 shrink-0 items-center justify-center rounded-xl border text-[11px] font-bold transition-colors cursor-pointer disabled:opacity-50 ${
                  voiceLang === "hi-IN"
                    ? "border-orange-300 bg-orange-50 text-orange-700"
                    : "border-stone-200 bg-white text-zinc-600 hover:bg-stone-50"
                }`}
              >
                {voiceLang === "hi-IN" ? "हि" : "EN"}
              </button>
            </div>
            <textarea
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={
                listening
                  ? voiceLang === "hi-IN"
                    ? "Listening in Hindi (हिन्दी)..."
                    : "Listening in English..."
                  : "Ask Genie for dishes, diets, or orders..."
              }
              className="max-h-32 min-h-[48px] flex-1 resize-none rounded-xl border border-stone-200 bg-stone-50/50 px-3.5 py-3 text-sm text-zinc-900 placeholder:text-zinc-400 focus-visible:border-orange-400 focus-visible:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-orange-500/30"
              aria-label="Message Genie"
              disabled={streaming}
            />
            <Button type="submit" size="lg" disabled={streaming || !input.trim()}>
              {streaming ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Send className="h-4 w-4" aria-hidden="true" />
              )}
              <span className="sr-only sm:not-sr-only">Send</span>
            </Button>
          </div>
          <p className="mt-2 text-[11px] text-zinc-400">
            Press Enter to send · Shift+Enter for new line · Checkout always requires explicit confirmation.
          </p>
        </form>
      </Card>
    </div>
  );
}
