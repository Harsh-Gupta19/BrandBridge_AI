import type { BrandProfile } from "@/services/Brands/types";

import { INDUSTRIES } from "./catalog";

// Product-category suggestions for D04, from what the brand's connected accounts and profile say
// about it (bio, name, industry) and the product name being typed. Deterministic keyword rules,
// like the creator content analysis (AGENTS.md rule 14); the backend can later replace this with
// an embedding or LLM classifier behind the same output.

const KEYWORDS: Record<string, string[]> = {
  snacks: ["snack", "chips", "crisps", "namkeen", "millet", "ragi", "jowar", "bajra", "makhana", "cookie", "biscuit", "puffs", "bar"],
  beverages: ["drink", "juice", "tea", "coffee", "beverage", "kombucha", "soda", "water", "smoothie", "lassi"],
  skincare: ["skin", "skincare", "serum", "moisturiser", "moisturizer", "sunscreen", "spf", "face wash", "cleanser", "beauty", "ayurvedic"],
  apparel: ["apparel", "clothing", "fashion", "wear", "tshirt", "t-shirt", "kurta", "saree", "denim", "sneaker", "shoes"],
  supplements: ["protein", "supplement", "whey", "vitamin", "nutrition", "fitness", "gym", "wellness"],
  gadgets: ["gadget", "earbuds", "headphone", "speaker", "smartwatch", "phone", "charger", "electronics", "tech"],
  app_service: ["app", "platform", "service", "subscription", "course", "learning", "fintech", "upi", "saas"],
};

const INDUSTRY_CATEGORIES: Record<string, string[]> = {
  food_beverage: ["snacks", "beverages"],
  beauty_personal_care: ["skincare"],
  fashion_apparel: ["apparel"],
  health_fitness: ["supplements"],
  consumer_electronics: ["gadgets"],
  finance: ["app_service"],
  education: ["app_service"],
  gaming_entertainment: ["app_service"],
};

/** Where a suggestion came from, for the hint under the field. */
export type SuggestionSource = "accounts" | "product" | "industry";

export interface CategorySuggestion {
  category: string;
  source: SuggestionSource;
}

/**
 * Categories for the industry: the catalogue mapping for a listed industry; for one the brand typed
 * under "Other", keyword matches on it, or else the typed industry itself as the category.
 */
function fromIndustry(industry: string | null): string[] {
  if (!industry?.trim()) return [];
  if (INDUSTRIES.some((entry) => entry.value === industry)) return INDUSTRY_CATEGORIES[industry] ?? [];
  const matched = matches(industry);
  return matched.length ? matched : [industry.trim()];
}

function matches(text: string): string[] {
  const lower = ` ${text.toLowerCase()} `;
  return Object.entries(KEYWORDS)
    .map(([category, words]) => ({
      category,
      hits: words.filter((word) => lower.includes(word)).length,
    }))
    .filter((entry) => entry.hits > 0)
    .sort((a, b) => b.hits - a.hits)
    .map((entry) => entry.category);
}

/**
 * Up to three categories, best first: the product name decides first, then what the connected
 * accounts said (bio and name, pre-filled into the profile), then the industry.
 */
export function suggestProductCategories(
  profile: BrandProfile,
  productName = "",
): CategorySuggestion[] {
  const accountText = [
    profile.description,
    profile.brand_name,
    ...profile.social_accounts.map((account) => account.display_name),
  ]
    .filter(Boolean)
    .join(" ");

  const ranked: CategorySuggestion[] = [
    ...matches(productName).map((category) => ({ category, source: "product" as const })),
    ...matches(accountText).map((category) => ({ category, source: "accounts" as const })),
    ...fromIndustry(profile.industry).map((category) => ({ category, source: "industry" as const })),
  ];
  const seen = new Set<string>();
  return ranked.filter((entry) => !seen.has(entry.category) && seen.add(entry.category)).slice(0, 3);
}
