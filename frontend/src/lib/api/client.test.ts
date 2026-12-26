import { describe, expect, it } from "vitest";
import { AUTH_TIMEOUT_MS, ApiError, getSafeAlternativesFromError } from "@/lib/api/client";
import {
  extractGroupCode,
  formatAllergenLabel,
  formatINR,
  formatPriceBand,
  formatSpiceLabel,
  getOpensAtLabel,
} from "@/lib/utils/format";

describe("format helpers", () => {
  it("formats INR values accurately", () => {
    expect(formatINR(500)).toContain("500");
    expect(formatINR("245.50")).toContain("245.5");
    expect(formatINR(null)).toBe("₹0");
  });

  it("formats price bands, allergens, and spice levels", () => {
    expect(formatPriceBand(1)).toBe("₹");
    expect(formatPriceBand(3)).toBe("₹₹₹");
    expect(formatAllergenLabel("tree_nut")).toBe("Tree Nut");
    expect(formatSpiceLabel(0)).toBe("No spice");
    expect(formatSpiceLabel(5)).toBe("Extra spicy");
  });

  it("formats IST reopening countdown for closed restaurants", () => {
    // 08:30 IST = 03:00 UTC -> opens at 10:00 IST in 1h 30m
    expect(
      getOpensAtLabel("10:00-23:00", true, new Date("2026-12-26T03:00:00Z")),
    ).toBe("Opens at 10:00 IST (in 1h 30m)");
    expect(getOpensAtLabel("10:00-23:00", false)).toBe("Closed (unavailable)");
  });

  it("extracts group share codes from full URLs, pasted messages, or bare codes", () => {
    expect(
      extractGroupCode("https://genie-ai-food-ordering.vercel.app/group/GRP-5URMYN"),
    ).toBe("GRP-5URMYN");
    expect(
      extractGroupCode("https://genie-ai-food-ordering.vercel.app/group/grp-5urmyn/?ref=wa#top"),
    ).toBe("GRP-5URMYN");
    expect(extractGroupCode("  grp-5urmyn  ")).toBe("GRP-5URMYN");
    expect(extractGroupCode("Join my order GRP-5URMYN please")).toBe("GRP-5URMYN");
    expect(extractGroupCode("not-a-valid-code")).toBeNull();
    expect(extractGroupCode("   ")).toBeNull();
  });
});

describe("ApiError safe alternatives extractor", () => {
  it("returns safe alternatives from backend diet/allergen rejection", () => {
    const err = new ApiError(422, "allergen_conflict", "Contains peanut", {
      safe_alternatives: [
        {
          dish_id: "D0001",
          name: "Mysore Masala Dosa",
          price: "343.00",
          veg_type: "veg",
          rating: "4.1",
        },
      ],
    });
    expect(getSafeAlternativesFromError(err)).toHaveLength(1);
    expect(getSafeAlternativesFromError(err)[0].dish_id).toBe("D0001");
  });

  it("returns empty array for unrelated errors", () => {
    expect(getSafeAlternativesFromError(new Error("boom"))).toEqual([]);
  });

  it("uses a cold-start-friendly timeout for auth requests", () => {
    expect(AUTH_TIMEOUT_MS).toBeGreaterThanOrEqual(60_000);
  });
});
