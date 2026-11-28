import {
  type Campaign,
  CampaignObjective,
  type CampaignRequirements,
  CampaignStatus,
  CampaignStep,
  type CampaignSummary,
  type CampaignWrite,
  CompetitorAction,
  CompetitorAssociation,
  type CompetitorEntry,
  Deliverable,
  DiscoveryMode,
  type Extraction,
} from "@/services/Campaigns/types";
import {
  type BrandDashboard,
  BrandProductStatus,
  type BrandQuarter,
  type PendingDecision,
} from "@/services/Brands/types";
import { Platform } from "@/services/Creators/types";

import { isBrandProfileComplete } from "@/features/brands/setup/brandSetupFlow";

import * as brandMock from "./brandMock";
import { MockConflict, newId, now } from "./connectionMock";

// An in-browser stand-in for the campaign API (D06–D09). Reading the brief is deterministic
// keyword matching, the same idea the backend parser will use first (AGENTS.md rule 14);
// nothing reaches a creator until the brand confirms (D08) and publishes (D09).

const STORAGE_KEY = "brandbridge.mock.campaigns";
const DISCOVERY_MS = 20_000;
export const PARSER_VERSION = "brief-rules-0.1";

/** Funnel numbers for seeded campaigns (mocks/brandSeeds.ts); others are worked out. */
export interface SeedFunnel {
  matched: number;
  invited: number;
  signed: number;
  committed_spend_inr: number;
}

type StoredCampaign = Campaign & {
  user: string;
  discovery_started_at: number | null;
  funnel?: SeedFunnel;
};

// Mirrors brief_reader._budget_range: two amounts joined by "-", "to" or ("between …") "and" are
// a budget only with a currency sign, "budget" just before, "rupees" just after, a unit or
// "between"; the upper one is at least ₹1,000; followers, ages, days and per-creator fees are not.
function budgetRange(text: string): { lower: number; upper: number; words: string } | null {
  const cur = String.raw`(?:₹|(?<![a-z])(?:rs\.?|inr)(?![a-z]))`;
  const amount = String.raw`(\d[\d,.]*)\s*(lakh|l|k|cr)?`;
  const pattern = new RegExp(
    String.raw`(\bbetween\s+)?(${cur})?\s?${amount}\s*(-|–|—|\bto\b|\band\b)\s*(${cur})?\s?${amount}(?![\w\d])`,
    "gi",
  );
  const notMoney =
    /^\s*\+?\s*(?:followers|subscribers|views|likes|years?|yrs?|days?|weeks?|months?|hours?|posts?|reels?|stor(?:y|ies)|videos?|creators?|%|percent|per\b|each\b|a creator)/i;
  const month = /^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i;
  for (const match of text.matchAll(pattern)) {
    const [, between, cur1, low, unit1, joiner, cur2, high, unit2] = match;
    const end = (match.index ?? 0) + match[0].length;
    if (joiner.toLowerCase() === "and" && !between) continue;
    const after = text.slice(end, end + 30);
    if (notMoney.test(after) || (!unit2 && month.test(after.trim()))) continue;
    const before = text.slice(Math.max(0, (match.index ?? 0) - 40), match.index ?? 0);
    const money =
      Boolean(cur1 || cur2 || between || unit1 || unit2) ||
      /^\s*(?:rupees|rs\.?|inr)\b/i.test(after) ||
      /\bbudget\b/i.test(before);
    const lower = rupees(low, unit1 ?? unit2);
    const upper = rupees(high, unit2 ?? unit1);
    if (!money || Number.isNaN(lower) || Number.isNaN(upper) || Math.max(lower, upper) < 1000)
      continue;
    return { lower: Math.min(lower, upper), upper: Math.max(lower, upper), words: match[0].trim() };
  }
  return null;
}

function loadAll(): Record<string, StoredCampaign> {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}") as Record<string, StoredCampaign>;
  } catch {
    return {};
  }
}

function saveAll(campaigns: Record<string, StoredCampaign>) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(campaigns));
  } catch {
    // Storage full or blocked: the mock just forgets on reload.
  }
}

brandMock.registerCampaigns({
  count: (brandId) =>
    Object.values(loadAll()).filter((campaign) => campaign.brand_profile_id === brandId).length,
  confirmed: (brandId) =>
    Object.values(loadAll()).some(
      (campaign) => campaign.brand_profile_id === brandId && campaign.confirmed_at,
    ),
});

// ---- Competitor registry ----------------------------------------------------------

export const COMPETITORS: CompetitorEntry[] = [
  { id: "c-haldiram", parent_entity: "Haldiram Snacks", brand: "Haldiram's", product_line: null, aliases: ["haldirams", "haldiram"] },
  { id: "c-lays", parent_entity: "PepsiCo India", brand: "Lay's", product_line: "Chips", aliases: ["lays", "lay's"] },
  { id: "c-kurkure", parent_entity: "PepsiCo India", brand: "Kurkure", product_line: null, aliases: ["kurkure"] },
  { id: "c-bingo", parent_entity: "ITC", brand: "Bingo!", product_line: null, aliases: ["bingo"] },
  { id: "c-tooyumm", parent_entity: "Guiltfree Industries", brand: "Too Yumm!", product_line: null, aliases: ["too yumm", "tooyumm"] },
  { id: "c-slurrp", parent_entity: "Wholsum Foods", brand: "Slurrp Farm", product_line: "Millet snacks", aliases: ["slurrp", "slurrp farm"] },
  { id: "c-yogabar", parent_entity: "Sproutlife Foods", brand: "Yoga Bar", product_line: null, aliases: ["yogabar", "yoga bar"] },
];

export function searchCompetitors(query: string): CompetitorEntry[] {
  const q = query.trim().toLowerCase();
  if (!q) return COMPETITORS.slice(0, 5);
  return COMPETITORS.filter(
    (entry) =>
      entry.brand.toLowerCase().includes(q) ||
      entry.parent_entity.toLowerCase().includes(q) ||
      entry.aliases.some((alias) => alias.includes(q)),
  );
}

// ---- Reading the brief --------------------------------------------------------------

const MONTHS = [
  "january", "february", "march", "april", "may", "june",
  "july", "august", "september", "october", "november", "december",
];
const CITIES = ["Mumbai", "Delhi", "Bengaluru", "Bangalore", "Pune", "Hyderabad", "Chennai", "Kolkata", "Nagpur", "Jaipur", "Ahmedabad"];
const STATES = ["Maharashtra", "Karnataka", "Tamil Nadu", "Telangana", "West Bengal", "Gujarat", "Rajasthan", "Uttar Pradesh"];

/** Words in a brief → taxonomy category ids (the backend reads more words; see brief_words.py). */
const CATEGORY_WORDS: [RegExp, string][] = [
  [/\b(food|snacks?|recipes?|cook(?:ing|s)?|millets?|chips|kitchen|meals?)\b/i, "food_and_cooking"],
  [/\b(health|healthy|nutrition|wellness|diet)\b/i, "health_and_wellness"],
  [/\b(fitness|gym|workouts?|protein)\b/i, "health_and_wellness"],
  [/\b(beauty|skincare|make-?up)\b/i, "beauty_and_personal_care"],
  [/\b(fashion|apparel|clothing|t-?shirts?|tees|style)\b/i, "fashion"],
  [/\b(travel|trips?)\b/i, "travel"],
  [/\b(parents?|parenting|moms?|mums?|kids)\b/i, "kids_and_parenting"],
  [/\b(tech|gadgets?|apps?)\b/i, "tech_and_gadgets"],
  [/\b(gaming|gamers?)\b/i, "other__gaming"],
  [/\b(finance|money|investing)\b/i, "education_and_finance__personal_finance_and_investing"],
  [/\b(festive|festival|diwali|gifting|lifestyle|home)\b/i, "lifestyle_and_daily_life"],
];

/** When the brief names no category, the product's category decides (brand_products.category). */
const PRODUCT_CATEGORY_TO_CREATOR: Record<string, string[]> = {
  snacks: ["food_and_cooking"],
  beverages: ["food_and_cooking"],
  skincare: ["beauty_and_personal_care__skincare"],
  apparel: ["fashion__clothing_and_styling"],
  supplements: ["health_and_wellness__nutrition_and_healthy_eating"],
  gadgets: ["tech_and_gadgets__smartphones_and_gadgets"],
  app_service: ["tech_and_gadgets__software_and_ai"],
};
const LANGUAGE_WORDS: Record<string, string> = {
  english: "en", hindi: "hi", marathi: "mr", tamil: "ta", telugu: "te", bengali: "bn", kannada: "kn",
};

function span(text: string, match: RegExpMatchArray | null) {
  if (!match || match.index == null) return null;
  return text.slice(match.index, match.index + match[0].length).trim();
}

function rupees(amount: string, unit: string | undefined) {
  const value = Number(amount.replace(/,/g, ""));
  const u = (unit ?? "").toLowerCase();
  if (u.startsWith("l")) return value * 100_000;
  if (u.startsWith("cr")) return value * 10_000_000;
  if (u === "k") return value * 1000;
  return value;
}

function isoDate(year: number, month: number, day: number) {
  return `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

interface Reading {
  objective: CampaignObjective | null;
  budget_min: number | null;
  budget_max: number | null;
  starts_on: string | null;
  ends_on: string | null;
  requirements: Omit<CampaignRequirements, "confirmed_at">;
  extraction: Extraction[];
  competitorIds: string[];
}

/** Deterministic reading of a brief. Each field carries its words and how sure the rule is. */
export function readBrief(
  brief: string,
  ticked: { platforms: Platform[]; deliverables: Deliverable[] },
  productCategory: string | null = null,
): Reading {
  const text = brief;
  const lower = brief.toLowerCase();
  const extraction: Extraction[] = [];
  const add = (field: Extraction["field"], confidence: number, source: string | null) =>
    extraction.push({ field, confidence, source_span: source });

  // Objective.
  const objectiveRules: [RegExp, CampaignObjective][] = [
    [/\b(launch(?:ing)?|new (?:flavour|flavor|product|range))\b/i, CampaignObjective.Launch],
    [/\b(sales|orders|conversions?|discount code|buy)\b/i, CampaignObjective.Sales],
    [/\b(awareness|reach|get the word out)\b/i, CampaignObjective.Awareness],
    [/\b(content|ugc|recipes?)\b/i, CampaignObjective.Content],
  ];
  // A stated objective wins; then the sales words, as a suggestion to check; then the rules.
  const statedValues: Record<string, CampaignObjective> = {
    launch: CampaignObjective.Launch,
    sales: CampaignObjective.Sales,
    conversion: CampaignObjective.Sales,
    conversions: CampaignObjective.Sales,
    orders: CampaignObjective.Sales,
    awareness: CampaignObjective.Awareness,
    reach: CampaignObjective.Awareness,
    content: CampaignObjective.Content,
    ugc: CampaignObjective.Content,
  };
  const stated = text.match(
    /\b(?:objective|goal|aim|focus|kpi)s?\s*(?:is|are|was|:|-|–)?\s*(?:to\s+)?(?:[\w']+\s+){0,3}?(launch\w*|sales|conversions?|orders|awareness|reach|content|ugc)\b/i,
  );
  const sales = text.match(
    /\b(discount codes?|promo codes?|coupons?(?: codes?)?|buy now|shop now|per sale)\b/i,
  );
  let objective: CampaignObjective | null = null;
  if (stated) {
    objective = statedValues[stated[1].toLowerCase()] ?? CampaignObjective.Launch;
    add("objective", 0.95, span(text, stated));
  } else if (sales) {
    objective = CampaignObjective.Sales;
    add("objective", 0.8, span(text, sales));
  } else {
    for (const [pattern, value] of objectiveRules) {
      const match = text.match(pattern);
      if (match) {
        objective = value;
        add("objective", 0.9, span(text, match));
        break;
      }
    }
    if (!objective) add("objective", 0.4, null);
  }

  // Budget: "₹2–3 lakh", "budget of 150000", "Rs 50k".
  let budget_min: number | null = null;
  let budget_max: number | null = null;
  const range = budgetRange(text);
  // A single amount that isn't a per-creator fee ("max 18k per creator" is read below).
  const single = [
    ...text.matchAll(
      /(?:₹|rs\.?|inr|budget(?:\s+(?:of|is|around|about|roughly|approx\.?))?)\s?(?:₹\s?)?([\d,.]+)\s*(lakh|l|k|cr)?\b(?!\s*(?:per|a|each)\s+creator)/gi,
    ),
  ].find((match) => /\d/.test(match[1]));
  if (range) {
    [budget_min, budget_max] = [range.lower, range.upper];
    add("budget", 0.93, range.words);
  } else if (single) {
    budget_max = rupees(single[1], single[2]);
    // "around 3 lakh" is a guess at a total: ask the brand to check it.
    const hedged = /around|about|roughly|approx/i.test(single[0]);
    add("budget", hedged ? 0.7 : 0.8, span(text, single));
  } else {
    add("budget", 0.3, null);
  }

  // Dates: "1 to 20 November", "in November", "Diwali".
  const year = new Date().getFullYear();
  let starts_on: string | null = null;
  let ends_on: string | null = null;
  // Full names or short ones ("12–26 Oct", "28 Oct to 3 Nov").
  const monthWord = MONTHS.map((name) => `${name.slice(0, 3)}(?:${name.slice(3)}|t)?`).join("|");
  const monthIndex = (word: string) => MONTHS.findIndex((name) => name.startsWith(word.slice(0, 3)));
  const dayRange = lower.match(
    new RegExp(`\\b(\\d{1,2})(?:\\s+(${monthWord}))?\\s*(?:-|–|to)\\s*(\\d{1,2})\\s+(${monthWord})\\b`),
  );
  const monthOnly = lower.match(new RegExp(`\\b(${monthWord})\\b`));
  if (dayRange) {
    const endMonth = monthIndex(dayRange[4]);
    starts_on = isoDate(year, dayRange[2] ? monthIndex(dayRange[2]) : endMonth, Number(dayRange[1]));
    ends_on = isoDate(year, endMonth, Number(dayRange[3]));
    add("dates", 0.92, span(text, dayRange));
  } else if (/diwali/.test(lower)) {
    starts_on = isoDate(year, 9, 20);
    ends_on = isoDate(year, 10, 10);
    add("dates", 0.7, span(text, text.match(/diwali/i)));
  } else if (monthOnly) {
    const month = monthIndex(monthOnly[1]);
    starts_on = isoDate(year, month, 1);
    ends_on = isoDate(year, month, new Date(year, month + 1, 0).getDate());
    add("dates", 0.75, span(text, text.match(new RegExp(`\\b${monthOnly[1]}\\b`, "i"))));
  } else {
    add("dates", 0.3, null);
  }

  // Deliverables and platforms: words in the brief plus anything ticked on D07.
  const deliverableRules: [RegExp, Deliverable][] = [
    [/\breels?\b/i, Deliverable.InstagramReel],
    [/\bstor(?:y|ies)\b/i, Deliverable.InstagramStory],
    [/\bcarousels?(?: posts?)?\b/i, Deliverable.InstagramCarousel],
    [/\b(?:instagram|static) posts?\b/i, Deliverable.InstagramPost],
    [/\bshorts?\b/i, Deliverable.YouTubeShort],
    [/\b(?:youtube|long[- ]form|long|dedicated) videos?\b/i, Deliverable.YouTubeVideo],
    // "go live" is about dates, not a deliverable: only a stream counts (as on the server).
    [/\b(?:live[- ]?streams?|youtube live)\b/i, Deliverable.YouTubeLive],
    [/\bbluesky\b/i, Deliverable.BlueskyPost],
  ];
  const content_types = new Set<Deliverable>(ticked.deliverables);
  let deliverableSpan: string | null = null;
  for (const [pattern, value] of deliverableRules) {
    const match = text.match(pattern);
    if (match) {
      content_types.add(value);
      deliverableSpan ??= span(text, match);
    }
  }
  add(
    "deliverables",
    deliverableSpan ? 0.88 : ticked.deliverables.length ? 0.95 : 0.35,
    deliverableSpan,
  );
  const platforms = new Set<Platform>(ticked.platforms);
  for (const value of content_types) {
    platforms.add(
      value.startsWith("INSTAGRAM")
        ? Platform.Instagram
        : value.startsWith("YOUTUBE")
          ? Platform.YouTube
          : Platform.Bluesky,
    );
  }
  const platformMatch = text.match(/\b(instagram|youtube|bluesky)\b/i);
  if (platformMatch) {
    platforms.add(platformMatch[1].toUpperCase() as Platform);
  }
  // A platform named outright, ticked, or implied by a deliverable ("Reel" → Instagram).
  add(
    "platforms",
    platformMatch || ticked.platforms.length ? 0.95 : platforms.size ? 0.88 : 0.3,
    span(text, platformMatch) ?? (platforms.size ? deliverableSpan : null),
  );

  // Where.
  const geographies: string[] = [];
  let geoSpan: string | null = null;
  for (const city of CITIES) {
    const match = text.match(new RegExp(`\\b${city}\\b`, "i"));
    if (match) {
      geographies.push(city === "Bangalore" ? "Bengaluru" : city);
      geoSpan ??= span(text, match);
    }
  }
  for (const state of STATES) {
    const match = text.match(new RegExp(`\\b${state}\\b`, "i"));
    if (match) {
      geographies.push(state);
      geoSpan ??= span(text, match);
    }
  }
  const tier = text.match(/\btier[- ]?(?:2|ii|two)\b/i);
  if (tier) geographies.push("Tier 2 cities");
  if (!geographies.length && /\bindia\b/i.test(text)) geographies.push("India");
  add("geographies", geographies.length ? 0.86 : 0.4, geoSpan ?? span(text, tier));
  if (!geographies.length) geographies.push("India");

  // Audience age: "25–35 year olds", "aged 18-24".
  // Needs an age word around it, so "20 to 30 October" isn't read as an age.
  const age =
    text.match(/\b(?:aged?|ages|audience(?: of| is)?)\s*(\d{2})\s*(?:-|–|to)\s*(\d{2})\b/i) ??
    text.match(/\b(\d{2})\s*(?:-|–|to)\s*(\d{2})\s*(?:years?|yrs?|y\/o|year[- ]olds?)\b/i);
  const target_age_min = age ? Number(age[1]) : null;
  const target_age_max = age ? Number(age[2]) : null;
  add("audience_age", age ? 0.85 : 0.35, span(text, age));

  // Languages.
  const languages: string[] = [];
  for (const [word, code] of Object.entries(LANGUAGE_WORDS)) {
    if (lower.includes(word)) languages.push(code);
  }
  // "Marathi or Hindi preferred" is a preference, not a rule: ask whether English works too.
  const languageMatch =
    text.match(/(?:english|hindi|marathi|tamil|telugu|bengali|kannada)(?:[\s,]+(?:or|and|&|\/)?\s*(?:english|hindi|marathi|tamil|telugu|bengali|kannada))*(?:\s+(?:preferred|ideally|if possible))?/i);
  const preferred = /preferred|ideally|if possible/i.test(languageMatch?.[0] ?? "");
  add("languages", languages.length ? (preferred ? 0.7 : 0.9) : 0.5, span(text, languageMatch));
  if (!languages.length) languages.push("en");

  // Minimum followers: "at least 20k followers".
  const followers = text.match(/([\d,.]+)\s*(k|lakh|l)?\+?\s*(?:followers|subscribers)/i);
  const min_followers = followers ? rupees(followers[1], followers[2]) : null;
  add("min_followers", followers ? 0.88 : 0.5, span(text, followers));

  // Most one creator is paid: "max 18k per creator", "up to ₹15,000 each creator".
  const maxRate = text.match(
    /(?:max(?:imum)?|up to|at most|capped at|cap of)?\s*(?:₹|rs\.?|inr)?\s?([\d,.]+)\s*(lakh|l|k)?\s*(?:per|a|each)\s+creator/i,
  );
  const max_rate_inr = maxRate ? rupees(maxRate[1], maxRate[2]) : null;
  add("max_rate", maxRate ? 0.9 : 0.5, span(text, maxRate));

  // Creator categories: words in the brief, or else the product's category.
  const preferred_categories: string[] = [];
  const categorySpans: string[] = [];
  for (const [pattern, category] of CATEGORY_WORDS) {
    const match = text.match(pattern);
    if (match && !preferred_categories.includes(category)) {
      preferred_categories.push(category);
      categorySpans.push(match[0]);
    }
  }
  if (!preferred_categories.length && productCategory) {
    preferred_categories.push(...(PRODUCT_CATEGORY_TO_CREATOR[productCategory] ?? []));
  }
  add(
    "categories",
    categorySpans.length ? 0.88 : preferred_categories.length ? 0.7 : 0.4,
    categorySpans.length ? categorySpans.slice(0, 3).join(" … ") : null,
  );

  // Rules creators must follow: "no miracle claims", "must be honest about health", "vegetarian only".
  const mandatory_constraints: string[] = [];
  const ruleSpans: string[] = [];
  const rulePatterns = [
    /\b(?:no|never|avoid|don't|do not)\s+(?!creators?\b|minimum\b|more\b|less\b)[^.,;—–-]{3,50}/gi,
    /\bmust\s+(?:be|not|show|mention|use|include)\s+[^.,;—–-]{3,50}/gi,
    /\b[\w-]+\s+only\b/gi,
  ];
  for (const pattern of rulePatterns) {
    for (const match of text.matchAll(pattern)) {
      const words = match[0].trim();
      if (/^(?:one|1|two|2)\s+only$/i.test(words)) continue;
      ruleSpans.push(words);
      mandatory_constraints.push(words.charAt(0).toUpperCase() + words.slice(1));
    }
  }
  add("rules", mandatory_constraints.length ? 0.86 : 0.5, ruleSpans[0] ?? null);

  // Exclusivity: "30 days exclusivity against other millet brands".
  const exclusivity =
    text.match(/(\d{1,3})\s*days?\s*(?:of\s+)?exclusiv\w*(?:\s+(?:against|vs\.?|with|from)\s+([^.;,]{3,60}))?/i) ??
    text.match(/exclusiv\w*\s+(?:for\s+)?(\d{1,3})\s*days?(?:\s+(?:against|vs\.?|with|from)\s+([^.;,]{3,60}))?/i);
  const exclusivity_days = exclusivity ? Number(exclusivity[1]) : null;
  const exclusivity_scope = exclusivity?.[2]?.trim().replace(/^other\s+/i, "") ?? null;
  add("exclusivity", exclusivity ? 0.9 : 0.5, span(text, exclusivity));

  // Competitors named in the brief.
  const competitorIds: string[] = [];
  let competitorSpan: string | null = null;
  for (const entry of COMPETITORS) {
    for (const alias of [entry.brand.toLowerCase(), ...entry.aliases]) {
      const index = lower.indexOf(alias.replace(/!$/, ""));
      if (index >= 0) {
        competitorIds.push(entry.id);
        competitorSpan ??= text.slice(index, index + alias.length);
        break;
      }
    }
  }
  add("competitors", competitorIds.length ? 0.82 : 0.6, competitorSpan);

  return {
    objective,
    budget_min,
    budget_max,
    starts_on,
    ends_on,
    competitorIds,
    extraction,
    requirements: {
      category: null,
      target_age_min,
      target_age_max,
      geographies,
      languages,
      platforms: [...platforms],
      content_types: [...content_types],
      min_followers,
      max_rate_inr,
      preferred_categories,
      mandatory_constraints,
      exclusivity_days,
      exclusivity_scope,
      physical_attendance: /\b(in person|visit|attend|event|store)\b/i.test(text),
      attendance_city: null,
    },
  };
}

// ---- Campaigns ----------------------------------------------------------------------

const ownedBy = (user: string, campaign: StoredCampaign | undefined) =>
  campaign && campaign.user === user ? campaign : undefined;

function advance(campaign: StoredCampaign) {
  if (
    campaign.discovery_running &&
    campaign.discovery_started_at != null &&
    Date.now() - campaign.discovery_started_at >= DISCOVERY_MS
  ) {
    campaign.discovery_running = false;
    campaign.discovery_started_at = null;
  }
}

/** Older stored campaigns predate these requirement fields. */
function normalise(campaign: StoredCampaign) {
  campaign.requirements = {
    ...campaign.requirements,
    preferred_categories: campaign.requirements.preferred_categories ?? [],
    mandatory_constraints: campaign.requirements.mandatory_constraints ?? [],
    exclusivity_days: campaign.requirements.exclusivity_days ?? null,
    exclusivity_scope: campaign.requirements.exclusivity_scope ?? null,
  };
  campaign.is_discoverable ??= true;
  return campaign;
}

function present({ user: _user, discovery_started_at: _started, funnel: _funnel, ...campaign }: StoredCampaign) {
  void _user;
  void _started;
  void _funnel;
  return structuredClone(normalise({ ...campaign } as StoredCampaign)) as Campaign;
}

/** Seeds a ready-made campaign (review accounts only, mocks/brandSeeds.ts). */
export function seedCampaign(user: string, campaign: Omit<StoredCampaign, "user" | "discovery_started_at">) {
  const all = loadAll();
  all[campaign.id] = { ...campaign, user, discovery_started_at: null };
  saveAll(all);
}

export { DISCOVERY_MS };

export function getCampaign(user: string, campaignId: string): Campaign | null {
  const all = loadAll();
  const campaign = ownedBy(user, all[campaignId]);
  if (!campaign) return null;
  advance(campaign);
  saveAll(all);
  return present(campaign);
}

export function listCampaigns(user: string): CampaignSummary[] {
  const all = loadAll();
  const products = brandMock.getProfile(user)?.products ?? [];
  const list = Object.values(all)
    .filter((campaign) => campaign.user === user)
    .map((campaign) => {
      advance(campaign);
      const live = [CampaignStatus.Published, CampaignStatus.Paused, CampaignStatus.Closed].includes(
        campaign.status,
      );
      const matched = campaign.funnel?.matched ?? (live && !campaign.discovery_running ? 24 : 0);
      return {
        id: campaign.id,
        title: campaign.title,
        product_id: campaign.product_id,
        product_name: products.find((product) => product.id === campaign.product_id)?.name ?? null,
        status: campaign.status,
        step: campaign.step,
        starts_on: campaign.starts_on,
        ends_on: campaign.ends_on,
        budget_max: campaign.budget_max,
        matched,
        invited: campaign.funnel?.invited ?? 0,
        signed: campaign.funnel?.signed ?? 0,
        committed_spend_inr: campaign.funnel?.committed_spend_inr ?? 0,
        discovery_running: campaign.discovery_running,
        updated_at: campaign.updated_at,
      } satisfies CampaignSummary;
    })
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  saveAll(all);
  return list;
}

export function createCampaign(user: string, body: CampaignWrite): Campaign {
  const brandId = brandMock.profileIdFor(user);
  if (!brandId) throw new MockConflict("Set up your brand profile before creating a campaign.");
  if (!isBrandProfileComplete(brandMock.getProfile(user))) {
    throw new MockConflict("Finish your brand profile (company details and a product) before creating a campaign.");
  }
  if (!body.describe) throw new MockConflict("A new campaign needs a name and a brief.");
  const campaign: StoredCampaign = {
    id: newId(),
    user,
    brand_profile_id: brandId,
    status: CampaignStatus.Draft,
    step: CampaignStep.Describe,
    title: "",
    product_id: null,
    raw_brief: "",
    objective: null,
    budget_min: null,
    budget_max: null,
    currency: "INR",
    starts_on: null,
    ends_on: null,
    preferred_platforms: [],
    content_formats: [],
    requirements: {
      category: null,
      target_age_min: null,
      target_age_max: null,
      geographies: [],
      languages: [],
      platforms: [],
      content_types: [],
      min_followers: null,
      max_rate_inr: null,
      preferred_categories: [],
      mandatory_constraints: [],
      exclusivity_days: null,
      exclusivity_scope: null,
      physical_attendance: false,
      attendance_city: null,
      confirmed_at: null,
    },
    extraction: [],
    parser_version: null,
    parsed_at: null,
    confirmed_at: null,
    discovery_policy: null,
    is_discoverable: true,
    competitor_policies: [],
    discovery_running: false,
    discovery_started_at: null,
    published_at: null,
    updated_at: now(),
  };
  applyWrite(user, campaign, body);
  const all = loadAll();
  all[campaign.id] = campaign;
  saveAll(all);
  return present(campaign);
}

export function updateCampaign(user: string, campaignId: string, body: CampaignWrite) {
  const all = loadAll();
  const campaign = ownedBy(user, all[campaignId]);
  if (!campaign) return null;
  advance(campaign);
  applyWrite(user, campaign, body);
  saveAll(all);
  return present(campaign);
}

const WEIGHTS: Record<DiscoveryMode, { novelty: number; diversity: number }> = {
  [DiscoveryMode.Conventional]: { novelty: 0.05, diversity: 0.1 },
  [DiscoveryMode.Adjacent]: { novelty: 0.2, diversity: 0.25 },
  [DiscoveryMode.FreshToVertical]: { novelty: 0.4, diversity: 0.3 },
  [DiscoveryMode.NoPreference]: { novelty: 0.15, diversity: 0.2 },
};

function applyWrite(user: string, campaign: StoredCampaign, body: CampaignWrite) {
  if (body.describe) {
    const describe = body.describe;
    const products = brandMock.getProfile(user)?.products ?? [];
    if (
      describe.product_id &&
      !products.some(
        (product) => product.id === describe.product_id && product.status === BrandProductStatus.Active,
      )
    ) {
      throw new MockConflict("That product isn't on your brand profile any more.");
    }
    Object.assign(campaign, {
      title: describe.title.trim(),
      product_id: describe.product_id,
      raw_brief: describe.raw_brief,
      preferred_platforms: describe.preferred_platforms,
      content_formats: describe.content_formats,
    });
    if (body.read_brief) {
      const reading = readBrief(
        describe.raw_brief,
        { platforms: describe.preferred_platforms, deliverables: describe.content_formats },
        products.find((product) => product.id === describe.product_id)?.category ?? null,
      );
      Object.assign(campaign, {
        objective: reading.objective,
        budget_min: reading.budget_min,
        budget_max: reading.budget_max,
        starts_on: reading.starts_on,
        ends_on: reading.ends_on,
        extraction: reading.extraction,
        requirements: { ...reading.requirements, confirmed_at: null },
        parser_version: PARSER_VERSION,
        parsed_at: now(),
        confirmed_at: null,
        status: CampaignStatus.Parsed,
        step: CampaignStep.CheckBrief,
        competitor_policies: reading.competitorIds.map((competitorId) => ({
          competitor: COMPETITORS.find((entry) => entry.id === competitorId)!,
          association_type: CompetitorAssociation.PaidPartnership,
          lookback_days: 180,
          action: CompetitorAction.Flag,
        })),
      });
    }
  }

  if (body.check) {
    if (campaign.status === CampaignStatus.Draft) {
      throw new MockConflict("Read the brief first, then check it.");
    }
    const check = body.check;
    if (check.budget_min != null && check.budget_max != null && check.budget_min > check.budget_max) {
      throw new MockConflict("The lowest budget is above the highest.");
    }
    const confirmedAt = now();
    Object.assign(campaign, {
      title: check.title.trim(),
      objective: check.objective,
      budget_min: check.budget_min,
      budget_max: check.budget_max,
      starts_on: check.starts_on,
      ends_on: check.ends_on,
      preferred_platforms: check.requirements.platforms,
      content_formats: check.requirements.content_types,
      requirements: { ...check.requirements, confirmed_at: confirmedAt },
      is_discoverable: check.is_discoverable,
      confirmed_at: confirmedAt,
      status:
        campaign.status === CampaignStatus.Parsed ? CampaignStatus.Ready : campaign.status,
      step: CampaignStep.Shortlist,
    });
    campaign.discovery_policy ??= {
      mode: DiscoveryMode.Adjacent,
      enable_fairness_rerank: true,
      novelty_weight: WEIGHTS[DiscoveryMode.Adjacent].novelty,
      diversity_lambda: WEIGHTS[DiscoveryMode.Adjacent].diversity,
    };
  }

  if (body.discovery) {
    if (!campaign.confirmed_at) {
      throw new MockConflict("Confirm the brief before shaping the shortlist.");
    }
    campaign.discovery_policy = {
      ...body.discovery,
      novelty_weight: WEIGHTS[body.discovery.mode].novelty,
      diversity_lambda: WEIGHTS[body.discovery.mode].diversity,
    };
  }
  if (body.competitors) {
    campaign.competitor_policies = body.competitors.map((write) => {
      const competitor = COMPETITORS.find((entry) => entry.id === write.competitor_id);
      if (!competitor) throw new MockConflict("We don't know that competitor yet.");
      return {
        competitor,
        association_type: write.association_type,
        lookback_days: write.lookback_days,
        action: write.action,
      };
    });
  }
  if (body.publish) {
    if (!campaign.confirmed_at) {
      throw new MockConflict("Confirm the brief before publishing.");
    }
    campaign.status = CampaignStatus.Published;
    campaign.published_at = campaign.published_at ?? now();
    campaign.discovery_running = true;
    campaign.discovery_started_at = Date.now();
  }
  campaign.updated_at = now();
}

// ---- D05 brand home ---------------------------------------------------------------------

const ACTIVITY_KEY = "brandbridge.mock.brandActivity";

/** Things that need collaborations to exist (applications, drafts, results); seeded for review. */
export interface SeedActivity {
  pending: PendingDecision[];
  quarter: Omit<BrandQuarter, "spent_share" | "spent_campaign">;
}

function loadActivity(): Record<string, SeedActivity> {
  try {
    return JSON.parse(localStorage.getItem(ACTIVITY_KEY) ?? "{}") as Record<string, SeedActivity>;
  } catch {
    return {};
  }
}

export function seedActivity(user: string, activity: SeedActivity) {
  const all = loadActivity();
  all[user] = activity;
  try {
    localStorage.setItem(ACTIVITY_KEY, JSON.stringify(all));
  } catch {
    // The mock just forgets.
  }
}

/** GET /brands/me/dashboard — worked out from the brand's campaigns plus seeded activity. */
export function dashboardFor(user: string): BrandDashboard | null {
  if (!brandMock.profileIdFor(user)) return null;
  const campaigns = listCampaigns(user);
  const all = loadAll();
  const activity = loadActivity()[user];
  const live = campaigns.filter((campaign) => campaign.status === CampaignStatus.Published);
  const briefs: PendingDecision[] = campaigns
    .filter((campaign) => campaign.status === CampaignStatus.Parsed)
    .map((campaign) => ({
      id: `brief-${campaign.id}`,
      kind: "BRIEF",
      title: campaign.title,
      detail: all[campaign.id]?.parsed_at ?? campaign.updated_at,
      campaign_id: campaign.id,
      creator_name: null,
      match: null,
    }));
  const biggest = [...live].sort((a, b) => (b.budget_max ?? 0) - (a.budget_max ?? 0))[0];
  const withSigned = live.filter((campaign) => campaign.signed > 0);
  return {
    pending: [...(activity?.pending ?? []), ...briefs],
    live_campaigns: live.length,
    committed_spend_inr: live.reduce((sum, campaign) => sum + campaign.committed_spend_inr, 0),
    budget_inr: live.reduce((sum, campaign) => sum + (campaign.budget_max ?? 0), 0),
    creators_signed: campaigns.reduce((sum, campaign) => sum + campaign.signed, 0),
    active_collaborations: withSigned.reduce((sum, campaign) => sum + campaign.signed, 0),
    active_collaborations_detail: withSigned.length
      ? withSigned.map((campaign) => `${campaign.signed} on ${campaign.title}`).join(" · ")
      : null,
    median_cpm_inr: activity?.quarter.median_cpm_inr ?? null,
    quarter: {
      spent_share:
        biggest?.budget_max ? biggest.committed_spend_inr / biggest.budget_max : null,
      spent_campaign: biggest?.title ?? null,
      median_cpm_inr: activity?.quarter.median_cpm_inr ?? null,
      completed_collaborations: activity?.quarter.completed_collaborations ?? 0,
      invitations_accepted: activity?.quarter.invitations_accepted ?? null,
      best_views: activity?.quarter.best_views ?? null,
      best_views_label: activity?.quarter.best_views_label ?? null,
    },
  };
}
