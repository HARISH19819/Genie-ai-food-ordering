import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

describe("liveSync", () => {
  beforeEach(() => {
    vi.resetModules();
    vi.stubGlobal("window", {
      localStorage: {
        setItem: vi.fn(),
      },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("delivers matching topic updates locally and respects unsubscribe", async () => {
    const { emitSync, subscribeSync } = await import("./liveSync");
    const received: string[] = [];
    const unsubscribe = subscribeSync(["cart", "orders"], (topic) => {
      received.push(topic);
    });

    emitSync("cart");
    emitSync("cart", { notifySelf: false });
    emitSync("profile");
    emitSync("orders");
    unsubscribe();
    emitSync("cart");

    expect(received).toEqual(["cart", "orders"]);
  });

  it("handles cross-tab storage fallback messages and ignores malformed payloads", async () => {
    const listeners = new Map<string, (ev: StorageEvent) => void>();
    const setItem = vi.fn();
    vi.stubGlobal("window", {
      localStorage: { setItem },
      addEventListener: (name: string, fn: (ev: StorageEvent) => void) => {
        listeners.set(name, fn);
      },
      removeEventListener: vi.fn(),
    });

    const { emitSync, subscribeSync } = await import("./liveSync");
    const received: string[] = [];
    subscribeSync(["cart"], (topic) => received.push(topic));

    emitSync("cart");
    // In environments without BroadcastChannel, localStorage fallback is invoked.
    expect(received).toEqual(["cart"]);

    const handler = listeners.get("storage");
    expect(handler).toBeDefined();

    // Ignore malformed JSON
    handler?.({ key: "genie-live-sync", newValue: "{not-json" } as StorageEvent);
    // Ignore unrelated key
    handler?.({
      key: "other-key",
      newValue: JSON.stringify({ topic: "cart", ts: Date.now(), sourceId: "other-tab" }),
    } as StorageEvent);
    // Accept valid cross-tab event
    handler?.({
      key: "genie-live-sync",
      newValue: JSON.stringify({ topic: "cart", ts: Date.now(), sourceId: "other-tab" }),
    } as StorageEvent);

    expect(received).toEqual(["cart", "cart"]);
  });
});
