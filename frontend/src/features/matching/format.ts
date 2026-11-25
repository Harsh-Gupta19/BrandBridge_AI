import { type TranslationKey, trans } from "@/i18n";
import type { PriceBand } from "@/services/Matching/types";

// Labels for API values. Numbers are shown as the API sent them; nothing is recomputed here.

export const rupees = (value: number | null | undefined): string =>
  value == null ? "–" : Math.round(value).toLocaleString("en-IN");

export const score = (value: number | null | undefined): string =>
  value == null ? "–" : value.toFixed(2);

export const percent = (value: number | null | undefined): string =>
  value == null ? "–" : String(Math.round(value * 100));

const known = (prefix: string, key: string | null | undefined): string => {
  if (!key) return "";
  const full = `${prefix}.${key}` as TranslationKey;
  const text = trans(full);
  return text === full ? key.replace(/_/g, " ").toLowerCase() : text;
};

export const ruleName = (code: string) => known("matching.rules", code);
export const outcomeName = (code: string) => known("matching.outcomes", code);
export const featureName = (name: string) => known("matching.features", name);
export const intentName = (id: string) => known("matching.intents", id);
export const sourceName = (source: string | null) => known("matching.sources", source ?? "computed");
export const modelName = (model: string | null) => known("matching.terms.models", model);

export interface PriceLike {
  band: PriceBand | null;
  overrun_inr?: number | null;
  overrun_pct?: number | null;
}

/** "Within budget" / "Above budget +₹5,000 (25%)" / "Price unknown". */
export function priceLabel(price: PriceLike | null | undefined): string {
  const band = price?.band ?? "PRICE_UNKNOWN";
  return trans(`matching.price.${band}` as TranslationKey, {
    amount: rupees(price?.overrun_inr),
    pct: price?.overrun_pct == null ? "–" : String(Math.round(price.overrun_pct)),
  });
}

/** The intents a campaign wants, largest first, as plain words. */
export const topIntents = (wanted: Record<string, number>, n = 2): string[] =>
  Object.entries(wanted)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, n)
    .map(([id]) => intentName(id));
