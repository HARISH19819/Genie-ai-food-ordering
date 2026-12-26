import type { ReactNode } from "react";

/**
 * Minimal, strictly safe Markdown renderer for assistant chat messages.
 *
 * Security: renders purely to React JSX elements with NO dangerouslySetInnerHTML
 * and NO raw HTML parsing, preventing XSS from model output or catalog text.
 * Supports paragraphs, headings, bullet lists, numbered lists, **bold**,
 * *italic*, and `inline code`.
 */
function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-${idx++}`;
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={key} className="font-semibold text-zinc-900">
          {token.slice(2, -2)}
        </strong>,
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={key}
          className="rounded bg-stone-200/80 px-1 py-0.5 font-mono text-[12px] text-zinc-800"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={key} className="italic">
          {token.slice(1, -1)}
        </em>,
      );
    } else {
      nodes.push(token);
    }
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

export function MarkdownText({ content }: { content: string }) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Heading (### / ## / #)
    const headingMatch = /^(#{1,3})\s+(.*)$/.exec(trimmed);
    if (headingMatch) {
      blocks.push(
        <p key={`h-${i}`} className="font-semibold text-zinc-900">
          {renderInline(headingMatch[2], `hi-${i}`)}
        </p>,
      );
      i += 1;
      continue;
    }

    // Unordered bullet list (- / * / •)
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: ReactNode[] = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        const itemText = lines[i].trim().replace(/^[-*•]\s+/, "");
        items.push(<li key={`ul-${i}`}>{renderInline(itemText, `uli-${i}`)}</li>);
        i += 1;
      }
      blocks.push(
        <ul key={`ulb-${i}`} className="list-disc space-y-1 pl-5">
          {items}
        </ul>,
      );
      continue;
    }

    // Ordered numbered list (1. / 2.)
    const orderedMatch = /^(\d+)\.\s+/.exec(trimmed);
    if (orderedMatch) {
      const startNum = Number(orderedMatch[1]);
      const items: ReactNode[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        const itemText = lines[i].trim().replace(/^\d+\.\s+/, "");
        items.push(<li key={`ol-${i}`}>{renderInline(itemText, `oli-${i}`)}</li>);
        i += 1;
      }
      blocks.push(
        <ol
          key={`olb-${i}`}
          start={startNum > 0 ? startNum : 1}
          className="list-decimal space-y-1 pl-5"
        >
          {items}
        </ol>,
      );
      continue;
    }

    // Paragraph (preserve soft line breaks inside a paragraph)
    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !/^(#{1,3})\s+/.test(lines[i].trim()) &&
      !/^[-*•]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i]);
      i += 1;
    }
    blocks.push(
      <p key={`p-${i}`} className="whitespace-pre-wrap">
        {paraLines.map((pl, idx) => (
          <span key={`pl-${i}-${idx}`}>
            {idx > 0 && "\n"}
            {renderInline(pl, `pi-${i}-${idx}`)}
          </span>
        ))}
      </p>,
    );
  }

  return <div className="space-y-2">{blocks}</div>;
}
