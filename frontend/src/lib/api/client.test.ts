import { describe, expect, it } from "vitest";
import { AUTH_TIMEOUT_MS, ApiError, getSafeAlternativesFromError } from "@/lib/api/client";
import {
  formatAllergenLabel,
  formatINR,
  formatPriceBand,
  formatSpiceLabel,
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
