import { describe, expect, it } from "vitest";

import { suggestProductCategories } from "@/features/brands/setup/categorySuggestions";

import { brandFixture } from "./fixtures/brandProfile";

describe("product category suggestions", () => {
  it("suggests from what the connected accounts said about the brand", () => {
    const profile = brandFixture({ description: "Millet snacks and ragi chips, baked not fried" });
    expect(suggestProductCategories(profile)[0]).toEqual({ category: "snacks", source: "accounts" });
  });

  it("lets the product name lead, then the accounts, then the industry", () => {
    const profile = brandFixture({ description: "Millet snacks", industry: "food_beverage" });
    const suggestions = suggestProductCategories(profile, "Cold brew coffee");
    expect(suggestions.map((entry) => entry.category)).toEqual(["beverages", "snacks"]);
    expect(suggestions[0].source).toBe("product");
  });

  it("falls back to the industry, and suggests nothing when there is nothing to go on", () => {
    expect(suggestProductCategories(brandFixture({ brand_name: "Glow", industry: "beauty_personal_care" }))).toEqual([
      { category: "skincare", source: "industry" },
    ]);
    expect(suggestProductCategories(brandFixture({ brand_name: "Zed" }))).toEqual([]);
  });
});
