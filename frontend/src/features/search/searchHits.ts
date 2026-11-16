import { Building2, type LucideIcon, Megaphone, Package, UserRound } from "lucide-react";

import { paths } from "@/app/paths";
import type { UserRole } from "@/services/Auth/types";
import type { SearchHit, SearchKind } from "@/services/Search/searchService";

// Shared by the command palette (A04) and the search results page (A05).

/** The order groups are shown in: what the role came to find comes first. */
export function kindOrder(role: UserRole | null): SearchKind[] {
  return role === "CREATOR"
    ? ["campaigns", "brands", "products", "creators"]
    : ["creators", "campaigns", "brands", "products"];
}

export const kindIcon: Record<SearchKind, LucideIcon> = {
  creators: UserRound,
  campaigns: Megaphone,
  brands: Building2,
  products: Package,
};

/** Where a hit opens, by what the signed-in role is allowed to see (null: no page yet). */
export function hitLink(hit: SearchHit, role: UserRole | null): string | null {
  switch (hit.kind) {
    case "creators":
      return paths.dashboard.creatorDetail(hit.id);
    case "campaigns":
      return role === "CREATOR"
        ? paths.dashboard.opportunityDetail(hit.id)
        : paths.dashboard.campaignDetail(hit.id);
    default:
      // A brand (or a product's brand) opens through one of its published campaigns.
      return role === "CREATOR" && hit.campaign_id
        ? paths.dashboard.brandView(hit.campaign_id)
        : null;
  }
}

const PLATFORMS = new Set(["INSTAGRAM", "YOUTUBE", "BLUESKY", "FACEBOOK"]);

/** A hit's tags split into platforms (upper case) and categories. */
export function splitTags(hit: SearchHit): { platforms: string[]; categories: string[] } {
  const platforms: string[] = [];
  const categories: string[] = [];
  for (const tag of hit.tags) {
    if (PLATFORMS.has(tag.toUpperCase())) platforms.push(tag.toUpperCase());
    else categories.push(tag);
  }
  return { platforms, categories };
}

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
