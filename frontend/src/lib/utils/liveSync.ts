"use client";

import { useEffect, useRef } from "react";

export type SyncTopic = "cart" | "orders" | "profile" | "conversations";
export type SyncReason = SyncTopic | "focus" | "poll";

interface SyncMessage {
  topic: SyncTopic;
  ts: number;
  sourceId: string;
}

const CHANNEL_NAME = "genie-live-sync";
const STORAGE_KEY = "genie-live-sync";
const VALID_TOPICS = new Set<SyncTopic>(["cart", "orders", "profile", "conversations"]);

const TAB_ID =
  typeof window !== "undefined" && typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `tab-${Math.random().toString(36).slice(2)}-${Date.now()}`;

type SyncListener = (topic: SyncTopic) => void;
const localListeners = new Set<SyncListener>();

let sharedChannel: BroadcastChannel | null | undefined;

function getChannel(): BroadcastChannel | null {
  if (typeof window === "undefined") return null;
  if (sharedChannel !== undefined) return sharedChannel;
  try {
    sharedChannel =
      typeof BroadcastChannel !== "undefined" ? new BroadcastChannel(CHANNEL_NAME) : null;
  } catch {
    sharedChannel = null;
  }
  return sharedChannel;
}

function isValidMessage(value: unknown): value is SyncMessage {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<SyncMessage>;
  return (
    typeof candidate.topic === "string" &&
    VALID_TOPICS.has(candidate.topic as SyncTopic) &&
    typeof candidate.sourceId === "string" &&
    typeof candidate.ts === "number"
  );
}

function notifyLocal(topic: SyncTopic) {
  localListeners.forEach((listener) => {
    try {
      listener(topic);
    } catch {
      // Isolate listener errors so other subscribers still update.
    }
  });
}

export interface EmitSyncOptions {
  /** Also notify subscribers in the same tab. Defaults to true. */
  notifySelf?: boolean;
}

/**
 * Broadcast a lightweight state-change signal locally and to other open tabs.
 * Runs purely inside the browser (zero backend/database requests).
 */
export function emitSync(topic: SyncTopic, options: EmitSyncOptions = {}): void {
  if (typeof window === "undefined") return;

  if (options.notifySelf !== false) {
    notifyLocal(topic);
  }

  const msg: SyncMessage = {
    topic,
    ts: Date.now(),
    sourceId: TAB_ID,
  };

  const channel = getChannel();
  if (channel) {
    try {
      channel.postMessage(msg);
      return;
    } catch {
      // Fall through to localStorage fallback below.
    }
  }

  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(msg));
  } catch {
    // Ignore storage quota / privacy-mode errors.
  }
}

/**
 * Subscribe to same-tab and cross-tab sync signals for specific topics.
 */
export function subscribeSync(topics: readonly SyncTopic[], onEvent: SyncListener): () => void {
  if (typeof window === "undefined") return () => {};

  const wanted = new Set<SyncTopic>(topics);
  const handleTopic = (topic: SyncTopic) => {
    if (wanted.has(topic)) onEvent(topic);
  };

  localListeners.add(handleTopic);

  const channel = getChannel();
  const onChannelMessage = (event: MessageEvent) => {
    if (isValidMessage(event.data) && event.data.sourceId !== TAB_ID) {
      handleTopic(event.data.topic);
    }
  };
  if (channel) {
    channel.addEventListener("message", onChannelMessage);
  }

  const onStorage = (event: StorageEvent) => {
    if (event.key !== STORAGE_KEY || !event.newValue) return;
    try {
      const parsed: unknown = JSON.parse(event.newValue);
      if (isValidMessage(parsed) && parsed.sourceId !== TAB_ID) {
        handleTopic(parsed.topic);
      }
    } catch {
      // Ignore malformed storage entries.
    }
  };
  window.addEventListener("storage", onStorage);

  return () => {
    localListeners.delete(handleTopic);
    if (channel) {
      channel.removeEventListener("message", onChannelMessage);
    }
    window.removeEventListener("storage", onStorage);
  };
}

export interface UseAutoSyncOptions {
  /** Enable/disable focus & poll revalidation. Defaults to true. */
  enabled?: boolean;
  /** Optional polling interval in ms (paused automatically while the tab is hidden). */
  pollIntervalMs?: number;
  /** Minimum cooldown between focus/visibility refreshes in ms. Defaults to 10_000. */
  focusCooldownMs?: number;
  /** Revalidate when returning to the tab. Defaults to true. */
  revalidateOnFocus?: boolean;
}

/**
 * Free-tier-friendly automatic revalidation hook:
 * - Instant same-tab & cross-tab updates via BroadcastChannel/storage (0 extra idle requests)
 * - Throttled refresh on tab focus / visibilitychange
 * - Optional polling that pauses automatically whenever the tab is hidden
 */
export function useAutoSync(
  topics: readonly SyncTopic[],
  onSync: (reason: SyncReason) => void,
  options: UseAutoSyncOptions = {},
): void {
  const {
    enabled = true,
    pollIntervalMs,
    focusCooldownMs = 10_000,
    revalidateOnFocus = true,
  } = options;

  const callbackRef = useRef(onSync);
  callbackRef.current = onSync;

  const lastFocusSyncRef = useRef<number>(Date.now());
  const topicKey = topics.join(",");

  useEffect(() => {
    if (!enabled) return;
    const topicList = topicKey ? (topicKey.split(",") as SyncTopic[]) : [];

    const unsubscribe =
      topicList.length > 0
        ? subscribeSync(topicList, (topic) => {
            lastFocusSyncRef.current = Date.now();
            callbackRef.current(topic);
          })
        : () => {};

    const triggerFocusSync = () => {
      if (!revalidateOnFocus) return;
      if (document.visibilityState !== "visible") return;
      const now = Date.now();
      if (now - lastFocusSyncRef.current < focusCooldownMs) return;
      lastFocusSyncRef.current = now;
      callbackRef.current("focus");
    };

    if (revalidateOnFocus) {
      window.addEventListener("focus", triggerFocusSync);
      document.addEventListener("visibilitychange", triggerFocusSync);
    }

    const pollTimer =
      pollIntervalMs && pollIntervalMs > 0
        ? window.setInterval(() => {
            if (document.visibilityState !== "visible") return;
            lastFocusSyncRef.current = Date.now();
            callbackRef.current("poll");
          }, pollIntervalMs)
        : null;

    return () => {
      unsubscribe();
      if (revalidateOnFocus) {
        window.removeEventListener("focus", triggerFocusSync);
        document.removeEventListener("visibilitychange", triggerFocusSync);
      }
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
      }
    };
  }, [enabled, topicKey, pollIntervalMs, focusCooldownMs, revalidateOnFocus]);
}
