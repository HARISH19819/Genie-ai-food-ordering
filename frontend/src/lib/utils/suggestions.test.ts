import { describe, expect, it } from "vitest";
import { getTimeOfDaySuggestions } from "./suggestions";

describe("getTimeOfDaySuggestions", () => {
  it("returns morning preview suggestions at 08:30 IST", () => {
    const res = getTimeOfDaySuggestions(new Date("2026-12-26T03:00:00Z"));
    expect(res.label.toLowerCase()).toContain("morning");
    expect(res.suggestions.length).toBeGreaterThanOrEqual(4);
  });

  it("returns late-night suggestions at 00:30 IST", () => {
    const res = getTimeOfDaySuggestions(new Date("2026-12-25T19:00:00Z"));
    expect(res.label.toLowerCase()).toContain("late-night");
    expect(res.suggestions.some((s) => s.toLowerCase().includes("bhai"))).toBe(true);
  });
});
