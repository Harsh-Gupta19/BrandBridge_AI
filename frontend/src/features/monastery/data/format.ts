import type { Interval } from "./types";

export function f3(value: number | null | undefined): string {
  return value === null || value === undefined || Number.isNaN(value) ? "—" : value.toFixed(3);
}

export function signed(value: number, digits = 3): string {
  return `${value >= 0 ? "+" : "−"}${Math.abs(value).toFixed(digits)}`;
}

export function interval(ci: Interval | undefined, withSign = false): string {
  if (!ci) return "";
  const show = withSign ? signed : f3;
  return `[${show(ci[0])}, ${show(ci[1])}]`;
}

export function percent(value: number, digits = 1): string {
  return `${(value * 100).toFixed(digits)}%`;
}

export function count(value: number): string {
  return value.toLocaleString("en-US");
}

/** Snake-case ids read as words: "editorial_format" → "editorial format". */
export function words(id: string): string {
  return id.replace(/__/g, " › ").replace(/_/g, " ");
}

/** Bar geometry (percent of the track) for a value and its interval on [lo, hi]. */
export function barGeometry(value: number, ci: Interval | undefined, lo = 0, hi = 1) {
  const pos = (x: number) => Math.min(100, Math.max(0, ((x - lo) / (hi - lo)) * 100));
  return {
    width: pos(value),
    whiskerLeft: ci ? pos(ci[0]) : null,
    whiskerWidth: ci ? pos(ci[1]) - pos(ci[0]) : null,
  };
}
