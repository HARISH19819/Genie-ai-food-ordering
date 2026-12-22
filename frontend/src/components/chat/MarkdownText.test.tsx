import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { MarkdownText } from "./MarkdownText";

describe("MarkdownText", () => {
  it("renders bold, italic, and inline code safely", () => {
    const html = renderToStaticMarkup(
      createElement(MarkdownText, {
        content: "Try **Chaat Hub 1** (*South Indian*) with `R001`.",
      }),
    );
    expect(html).toContain("<strong");
    expect(html).toContain("Chaat Hub 1");
    expect(html).toContain("<em");
    expect(html).toContain("South Indian");
    expect(html).toContain("<code");
    expect(html).toContain("R001");
    expect(html).not.toContain("**Chaat Hub 1**");
  });

  it("renders unordered and ordered lists", () => {
    const html = renderToStaticMarkup(
      createElement(MarkdownText, {
        content: "Summary:\n- **Subtotal:** ₹686.00\n- **Delivery:** ₹40.00\n\n1. First\n2. Second",
      }),
    );
    expect(html).toContain("<ul");
    expect(html).toContain("<ol");
    expect(html.match(/<li/g)?.length).toBe(4);
  });

  it("escapes raw HTML / script tags to prevent XSS", () => {
    const html = renderToStaticMarkup(
      createElement(MarkdownText, {
        content: 'Untrusted <script>alert("xss")</script> & <img src=x onerror=alert(1)>',
      }),
    );
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain("&lt;img");
  });
});
