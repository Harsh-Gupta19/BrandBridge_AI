import { describe, expect, it } from "vitest";

import { readBrief } from "@/mocks/campaignMock";

// The brief from the V8 mockup (D07/D08).
const MOCKUP_BRIEF =
  "We're launching our Diwali gifting box. Looking for Maharashtra food creators who can do one Reel plus a couple of Stories, 12–26 Oct. Budget around 3 lakh total, max 18k per creator. Must be honest about health — no miracle claims. Marathi or Hindi preferred. 30 days exclusivity against other millet brands.";

describe("brief reader: preferences and terms", () => {
  const reading = readBrief(MOCKUP_BRIEF, { platforms: [], deliverables: [] });
  const confidence = (field: string) => reading.extraction.find((entry) => entry.field === field)!.confidence;

  it("reads short month names and ranges across months", () => {
    expect(reading.starts_on?.slice(5)).toBe("10-12");
    expect(reading.ends_on?.slice(5)).toBe("10-26");
    const across = readBrief("Two Reels between 28 Oct to 3 Nov in Pune, budget 1 lakh.", {
      platforms: [],
      deliverables: [],
    });
    expect(across.starts_on?.slice(5)).toBe("10-28");
    expect(across.ends_on?.slice(5)).toBe("11-03");
  });

  it("reads the per-creator cap separately from the total budget", () => {
    expect(reading.requirements.max_rate_inr).toBe(18_000);
    expect(reading.budget_max).toBe(300_000);
    expect(confidence("budget")).toBeLessThan(0.85); // "around" → please check
  });

  it("reads where, languages (a preference), categories, rules and exclusivity", () => {
    expect(reading.requirements.geographies).toContain("Maharashtra");
    expect(reading.requirements.languages).toEqual(["hi", "mr"]);
    expect(confidence("languages")).toBeLessThan(0.85);
    expect(reading.requirements.preferred_categories).toEqual(
      expect.arrayContaining(["food_and_cooking", "health_and_wellness", "lifestyle_and_daily_life"]),
    );
    expect(reading.requirements.mandatory_constraints.join(" ")).toMatch(/miracle claims/i);
    expect(reading.requirements.exclusivity_days).toBe(30);
    expect(reading.requirements.exclusivity_scope).toMatch(/millet brands/);
  });

  it("falls back to the product's category when the brief names none", () => {
    const plain = readBrief("We want 3 creators in Pune to make Reels in December, budget 1 lakh.", {
      platforms: [],
      deliverables: [],
    }, "apparel");
    expect(plain.requirements.preferred_categories).toEqual(["fashion__clothing_and_styling"]);
  });
});
