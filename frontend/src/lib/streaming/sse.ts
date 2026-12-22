import type { ParsedSSEEvent } from "@/types/api";

/**
 * Incremental Server-Sent Events parser.
 * Handles partial network chunks, multiple events per chunk, CRLF/LF endings,
 * multi-line data fields, and safely skips malformed non-JSON frames.
 */
export class SSEParser {
  private buffer = "";

  push(chunk: string): ParsedSSEEvent[] {
    this.buffer += chunk.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    const events: ParsedSSEEvent[] = [];

    let delimiterIdx = this.buffer.indexOf("\n\n");
    while (delimiterIdx !== -1) {
      const rawBlock = this.buffer.slice(0, delimiterIdx);
      this.buffer = this.buffer.slice(delimiterIdx + 2);
      const parsed = this.parseBlock(rawBlock);
      if (parsed) events.push(parsed);
      delimiterIdx = this.buffer.indexOf("\n\n");
    }

    return events;
  }

  flush(): ParsedSSEEvent[] {
    const trailing = this.buffer.trim();
    this.buffer = "";
    if (!trailing) return [];
    const parsed = this.parseBlock(trailing);
    return parsed ? [parsed] : [];
  }

  private parseBlock(block: string): ParsedSSEEvent | null {
    const lines = block.split("\n");
    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of lines) {
      if (!line || line.startsWith(":")) continue;
      const colonIdx = line.indexOf(":");
      const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
      let value = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
      if (value.startsWith(" ")) value = value.slice(1);

      if (field === "event") {
        eventName = value.trim() || "message";
      } else if (field === "data") {
        dataLines.push(value);
      }
    }

    if (dataLines.length === 0) return null;
    const rawData = dataLines.join("\n");
    try {
      const parsed = JSON.parse(rawData) as unknown;
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        return { event: eventName, data: parsed as Record<string, unknown> };
      }
      return { event: eventName, data: { value: parsed } };
    } catch {
      return null;
    }
  }
}

export async function consumeSSEStream(
  response: Response,
  onEvent: (event: ParsedSSEEvent) => void,
): Promise<void> {
  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SSEParser();

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      const text = decoder.decode(value, { stream: true });
      for (const evt of parser.push(text)) {
        onEvent(evt);
      }
    }
    const finalChunk = decoder.decode();
    if (finalChunk) {
      for (const evt of parser.push(finalChunk)) onEvent(evt);
    }
    for (const evt of parser.flush()) onEvent(evt);
  } finally {
    reader.releaseLock();
  }
}
