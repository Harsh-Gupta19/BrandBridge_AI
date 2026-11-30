import { paths } from "@/app/paths";

// Shared by the search palette (A04 / A04b) and the results pages (A05 / A05b / A05c).

/** The results page for a query (A05 / A05b), with the brand's campaign when there is one. */
export const searchResultsPath = (q: string, campaignId?: string | null) => {
  const params = new URLSearchParams({ q });
  if (campaignId) params.set("campaign", campaignId);
  return `${paths.dashboard.search}?${params.toString()}`;
};

/** The words of a query, for highlighting where a result mentions them. */
export function queryWords(q: string): string[] {
  return q
    .trim()
    .split(/\s+/)
    .filter((w) => w.length >= 2);
}

/** Splits text into plain and matching parts (case-insensitive), in order. */
export function markParts(text: string, words: string[]): { text: string; hit: boolean }[] {
  if (!words.length) return [{ text, hit: false }];
  const escaped = words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(`(${escaped.join("|")})`, "gi");
  return text
    .split(pattern)
    .filter(Boolean)
    .map((part) => ({
      text: part,
      hit: words.some((w) => w.toLowerCase() === part.toLowerCase()),
    }));
}

const RECENT_KEY = "brandbridge.recentSearches";

/** The last few searches on this device (a convenience; empty when storage is blocked). */
export function readRecent(): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]") as unknown;
    return Array.isArray(raw) ? raw.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function rememberSearch(q: string): void {
  const term = q.trim();
  if (term.length < 2) return;
  try {
    const next = [term, ...readRecent().filter((x) => x.toLowerCase() !== term.toLowerCase())];
    localStorage.setItem(RECENT_KEY, JSON.stringify(next.slice(0, 5)));
  } catch {
    // Storage blocked: recent searches are only a convenience.
  }
}

const CAMPAIGN_KEY = "brandbridge.searchCampaign";

/** The campaign a brand's search is ranked for (A04b "Ranked for"), kept on this device. */
export function readSearchCampaign(): string | null {
  try {
    return localStorage.getItem(CAMPAIGN_KEY);
  } catch {
    return null;
  }
}

export function rememberSearchCampaign(campaignId: string): void {
  try {
    localStorage.setItem(CAMPAIGN_KEY, campaignId);
  } catch {
    // Storage blocked: the first live campaign is used instead.
  }
}
