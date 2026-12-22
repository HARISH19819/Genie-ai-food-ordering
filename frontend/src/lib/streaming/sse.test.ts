import { describe, expect, it } from "vitest";
import { SSEParser } from "@/lib/streaming/sse";

describe("SSEParser", () => {
  it("parses events split across arbitrary partial chunks", () => {
    const parser = new SSEParser();
    const part1 = parser.push('event: conversation_started\nda');
    expect(part1).toEqual([]);

    const part2 = parser.push('ta: {"conversation_id":"abc","checkout_state":"DISCOVERY"}\n\n');
    expect(part2).toEqual([
      {
        event: "conversation_started",
        data: { conversation_id: "abc", checkout_state: "DISCOVERY" },
      },
    ]);
  });

  it("handles multiple events in a single chunk and CRLF endings", () => {
    const parser = new SSEParser();
    const events = parser.push(
      'event: tool_started\r\ndata: {"tool_name":"search_restaurants"}\r\n\r\n' +
        'event: tool_completed\r\ndata: {"tool_name":"search_restaurants","status":"success"}\r\n\r\n' +
        'event: assistant_delta\r\ndata: {"delta":"Found ₹200 options"}\r\n\r\n',
    );

    expect(events.map((e) => e.event)).toEqual([
      "tool_started",
      "tool_completed",
      "assistant_delta",
    ]);
    expect(events[2].data.delta).toBe("Found ₹200 options");
  });

  it("handles multi-line data fields and skips malformed JSON safely", () => {
    const parser = new SSEParser();
    const events = parser.push(
      "event: error\ndata: not-json\n\n" +
        'event: done\ndata: {"status":\ndata: "completed"}\n\n',
    );
    expect(events).toEqual([{ event: "done", data: { status: "completed" } }]);
  });

  it("flushes trailing event without final double newline", () => {
    const parser = new SSEParser();
    expect(parser.push('event: done\ndata: {"status":"ok"}')).toEqual([]);
    expect(parser.flush()).toEqual([{ event: "done", data: { status: "ok" } }]);
  });
});
