import { deliverableLabel } from "@/features/campaigns/campaignFlow";
import { type TranslationKey, trans } from "@/i18n";
import type { Deliverable } from "@/services/Campaigns/types";
import type { CardAdjustment, DeliverableLine, PriceBand } from "@/services/Matching/types";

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

/** A card adjustment's name: "Bundle: Festive pack" / "Minimum per collaboration". */
export function adjustmentLabel(adjustment: CardAdjustment): string {
  return adjustment.kind === "BUNDLE"
    ? trans("matching.card.bundle", { name: adjustment.label ?? "" })
    : trans("matching.card.minimum");
}

/** "−₹12,000" for a saving, "+₹3,000" for a top-up. */
export function signedRupees(value: number): string {
  return `${value < 0 ? "−" : "+"}₹${rupees(Math.abs(value))}`;
}

/** Whether a line with no rate of its own is priced by a covering bundle ("in the bundle"). */
export const coveredByBundle = (adjustments: CardAdjustment[] | undefined): boolean =>
  (adjustments ?? []).some((adjustment) => adjustment.covers_lines);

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

/** "MI" from "Meera Iyer"; "?" when there is no name. */
export const initials = (name: string | null | undefined): string =>
  (name ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("") || "?";

/** "1,84,200" followers, compact: "18.4k", "1.2M". */
export function compactCount(value: number | null | undefined): string {
  if (value == null) return "–";
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1).replace(/\.0$/, "")}k`;
  return String(value);
}

/** "12 Oct" from an ISO date or datetime. */
export function shortDate(value: string | null | undefined): string {
  if (!value) return "–";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "–"
    : date.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/** "12–26 Oct" / "28 Dec – 5 Jan" / "–". */
export function dateWindow(start: string | null | undefined, end: string | null | undefined): string {
  if (!start && !end) return "–";
  return `${shortDate(start)} – ${shortDate(end)}`;
}

/** "Instagram Reel + 2 × Instagram Story". */
export function bundleText(lines: DeliverableLine[] | undefined): string {
  return (lines ?? [])
    .map((line) => {
      const label = deliverableLabel(line.content_type as Deliverable);
      return line.count > 1 ? `${line.count} × ${label}` : label;
    })
    .join(" + ");
}


/** A stable small number from an id, to pick an avatar tone. */
export const toneOf = (id: string): number => [...id].reduce((sum, ch) => sum + ch.charCodeAt(0), 0);

/** "1st", "2nd", "40th"; "–" when there is no rank. */
export const ordinal = (n: number | null | undefined): string => {
  if (n == null) return "–";
  const tail = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${tail}`;
};

/** E01's rank badge: the position in the list (1, 2, 3...); the full-run rank only when it
 * differs, for the tooltip. */
export function rankBadge(row: { position?: number | null; rank?: number | null }): {
  shown: number | null;
  fullRank: number | null;
} {
  const shown = row.position ?? row.rank ?? null;
  const rank = row.rank ?? null;
  return { shown, fullRank: rank != null && rank !== shown ? rank : null };
}
