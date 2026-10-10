// Number and date formatting for creator setup. Figures come from the API; these only shape them.

const compact = new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat("en-IN");
const percent = new Intl.NumberFormat("en-IN", { style: "percent", maximumFractionDigits: 1 });

/** 84200 -> "84.2K" */
export function formatCompact(value: number | null | undefined) {
  return value == null ? "—" : compact.format(value);
}

/** 84200 -> "84,200" */
export function formatNumber(value: number | null | undefined) {
  return value == null ? "—" : whole.format(value);
}

/** 0.047 -> "4.7%" */
export function formatPercent(value: number | null | undefined) {
  return value == null ? "—" : percent.format(value);
}

/** 0.41 -> 41 */
export function toWholePercent(value: number) {
  return Math.round(value * 100);
}

/** "13 Oct, 09:12" */
export function formatDateTime(iso: string | null | undefined) {
  if (!iso) return "—";
  const date = new Date(iso);
  const day = date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return `${day}, ${time}`;
}

/** "14 Dec 2026" */
export function formatDate(iso: string | null | undefined) {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

/** "13 Oct" */
export function formatShortDate(iso: string) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
  });
}

/** Two-letter initials for an avatar fallback. */
export function initials(name: string | null | undefined) {
  const parts = (name ?? "")
    .trim()
    .split(/[\s._-]+/)
    .filter(Boolean);
  return (
    parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : (parts[0] ?? "?").slice(0, 2)
  ).toUpperCase();
}
