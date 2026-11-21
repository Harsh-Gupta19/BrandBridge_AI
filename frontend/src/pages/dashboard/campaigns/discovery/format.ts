// Small formatters shared by the discovery screens.
import { type TranslationKey, lookup } from "@/i18n/translate";

export function compactNumber(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 10_000 ? 0 : 1)}k`;
  return String(n);
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");
}

export function percent(value: number | null): string {
  return value === null ? "—" : `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
}

/** 1 -> "1st", 2 -> "2nd", 11 -> "11th": a place in the ranked list. */
export function ordinal(n: number): string {
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return `${n}th`;
  return `${n}${["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
}

/** "16 Nov" (with the year when it is not this year); "" for no date. */
export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    ...(sameYear ? {} : { year: "numeric" }),
  });
}

/** The dictionary text for a stored code, or the code in plain words when it has no entry. */
function codeLabel(prefix: string, code: string): string {
  const key = `${prefix}.${code}`;
  const text = lookup(key as TranslationKey);
  return text ?? code.replace(/_/g, " ").toLowerCase();
}

/** INSTAGRAM -> "Instagram". */
export function platformLabel(code: string): string {
  return codeLabel("creatorView.platformName", code.toUpperCase());
}

/** INSTAGRAM_REEL -> "Reel". */
export function deliverableLabel(code: string): string {
  return codeLabel("creatorView.deliverable", code.toUpperCase());
}

/** The campaign's ask in a line: "Reel + Story + Video". */
export function bundleLabel(contentTypes: string[]): string {
  return contentTypes.map(deliverableLabel).join(" + ");
}
