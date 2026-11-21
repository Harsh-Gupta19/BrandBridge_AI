import {
  Building2,
  FileText,
  type LucideIcon,
  Megaphone,
  Package,
  UserRound,
} from "lucide-react";

import { paths } from "@/app/paths";
import { trans } from "@/i18n";
import type { UserRole } from "@/services/Auth/types";
import type { ProposalStatus, ProposalSummary } from "@/services/Proposals/types";
import type { SearchResult } from "@/services/Search/searchService";
import { formatCurrency } from "@/utils/formatCurrency";

// The command palette's (A04) view of search results. The hits come from main's ranked search
// (`GET /search`, shown in full on the search page); the palette groups them by kind.

/** The groups of a ranked-search answer. Products are not indexed by the ranked search. */
export type SearchKind = "creators" | "campaigns" | "brands" | "products";

export interface SearchHit {
  kind: SearchKind;
  id: string;
  title: string;
  subtitle: string | null;
  /** `name`: the words matched; `similar`: only the meaning did. */
  reason: "name" | "similar";
  similarity: number | null;
  tags: string[];
  brand_id: string | null;
  /** Brands: a published campaign to open the brand view through (not known from search). */
  campaign_id: string | null;
}

/**
 * What a result can be. The search kinds come from `GET /search`; proposals are the user's own
 * (`GET /proposals`), matched in the browser on the campaign and the other party.
 */
export type HitKind = SearchKind | "proposals";

const GROUP_OF = { creator: "creators", campaign: "campaigns", brand: "brands" } as const;

/** Main's ranked hits (one list, best first) split into the palette's groups, order kept. */
export function rankedGroups(result: SearchResult): Partial<Record<SearchKind, SearchHit[]>> {
  const groups: Partial<Record<SearchKind, SearchHit[]>> = {};
  for (const item of result.items) {
    const kind = GROUP_OF[item.kind];
    (groups[kind] ??= []).push({
      kind,
      id: item.id,
      title: item.title,
      subtitle: item.snippet || null,
      reason: item.lexical_score > 0 ? "name" : "similar",
      similarity: item.semantic_similarity,
      tags: [],
      // A brand hit is its own brand; a campaign hit carries its brand.
      brand_id: item.kind === "brand" ? item.id : item.brand_id,
      campaign_id: null,
    });
  }
  return groups;
}

export interface Hit extends Omit<SearchHit, "kind"> {
  kind: HitKind;
  /** Proposals only: where the proposal stands. */
  status?: ProposalStatus;
}

/**
 * The groups a role searches, in the order shown: what the role came to find comes first.
 * A creator does not search other creators (the mockup's creator search is campaigns, brands,
 * proposals and documents; main's ranked search scopes creator mode the same way).
 */
export function kindOrder(role: UserRole | null): HitKind[] {
  return role === "CREATOR"
    ? ["campaigns", "brands", "proposals", "products"]
    : ["creators", "campaigns", "proposals", "brands", "products"];
}

export const kindIcon: Record<HitKind, LucideIcon> = {
  creators: UserRound,
  campaigns: Megaphone,
  brands: Building2,
  products: Package,
  proposals: FileText,
};

/**
 * Where a hit opens, by what the signed-in role is allowed to see (null: no page to open).
 * `ownBrandId` is the brand profile of a signed-in brand: its own campaigns, brand and products
 * open in its own pages; another brand's campaign has no page a brand may open (the API
 * answers 403), so it gets no link.
 */
export function hitLink(
  hit: Hit,
  role: UserRole | null,
  ownBrandId?: string | null,
): string | null {
  switch (hit.kind) {
    case "proposals":
      return paths.dashboard.proposalDetail(hit.id);
    case "creators":
      return paths.dashboard.creatorDetail(hit.id);
    case "campaigns":
      if (role === "CREATOR") return paths.dashboard.opportunityDetail(hit.id);
      return ownBrandId && hit.brand_id === ownBrandId
        ? paths.dashboard.campaignDetail(hit.id)
        : null;
    case "brands":
    case "products":
      // A creator opens a brand (or a product's brand) through one of its published campaigns.
      if (role === "CREATOR")
        return hit.campaign_id ? paths.dashboard.brandView(hit.campaign_id) : null;
      if (!ownBrandId || hit.brand_id !== ownBrandId) return null;
      return hit.kind === "brands"
        ? paths.dashboard.brandSetup.company
        : paths.dashboard.brandSetup.products;
  }
}

/**
 * The user's proposals that mention every searched word, in the campaign title or the other
 * party's name. Newest first, as the API lists them.
 */
export function proposalHits(items: ProposalSummary[], q: string): Hit[] {
  const words = queryWords(q).map((w) => w.toLowerCase());
  if (!words.length) return [];
  return items
    .filter((p) => {
      const text = `${p.campaign.title} ${p.brand.name} ${p.creator.name}`.toLowerCase();
      return words.every((w) => text.includes(w));
    })
    .map((p) => {
      const other = p.my_side === "BRAND" ? p.creator.name : p.brand.name;
      return {
        kind: "proposals" as const,
        id: p.id,
        title: `${p.campaign.title} · ${trans("proposals.version", { n: p.current_version })}`,
        subtitle:
          [
            other,
            p.amount != null ? formatCurrency(p.amount, p.currency) : null,
            trans(`proposals.box.${p.box}`),
          ]
            .filter(Boolean)
            .join(" · ") || null,
        reason: "name" as const,
        similarity: null,
        tags: [],
        brand_id: p.brand.id,
        campaign_id: p.campaign.id,
        status: p.status,
      };
    });
}

const PLATFORMS = new Set(["INSTAGRAM", "YOUTUBE", "BLUESKY", "FACEBOOK"]);

/** A hit's tags split into platforms (upper case) and categories. */
export function splitTags(hit: Hit): { platforms: string[]; categories: string[] } {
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
