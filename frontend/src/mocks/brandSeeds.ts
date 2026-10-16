import { readBrief } from "./campaignMock";
import * as brandMock from "./brandMock";
import * as campaignMock from "./campaignMock";
import * as connectionMock from "./connectionMock";

import { BrandProductStatus, BrandSetupStep } from "@/services/Brands/types";
import {
  type Campaign,
  CampaignStatus,
  CampaignStep,
  DiscoveryMode,
} from "@/services/Campaigns/types";
import { ConnectionMode } from "@/services/Integrations/types";
import { Platform } from "@/services/Creators/types";
import { ProfileKind } from "@/services/Integrations/types";

/**
 * Test accounts for reviewing the brand side (mock modes only; delete with the mocks).
 * - `brand.noaccount@example.com`: no seed — starts empty and types everything.
 * - `brand.connected@example.com`: Instagram and YouTube (@greenleaf.snacks) already connected the
 *   first time brand setup opens; the company profile is pre-filled through the normal rules and
 *   setup resumes at D02 "What we found".
 * - `brand.live@example.com`: Aurum Foods, set up and published, with four campaigns (two live,
 *   one draft waiting to be confirmed, one closed), creators waiting on a decision and this
 *   quarter's numbers — what D05 and D06 look like for a brand in full swing (V8 mockups).
 */
export const SEEDED_BRAND_EMAILS = {
  noAccount: "brand.noaccount@example.com",
  connected: "brand.connected@example.com",
  live: "brand.live@example.com",
};

const DAY = 24 * 60 * 60 * 1000;

function connectSeeded(user: string, handle: string) {
  const connectionIds = [Platform.Instagram, Platform.YouTube].map(
    (platform) =>
      connectionMock.startConnection(
        platform,
        {
          handle,
          mode: ConnectionMode.OAuth,
          creator_id: null,
          profile_kind: ProfileKind.Brand,
          profile_id: null,
        },
        { finished: true },
      ).id,
  );
  return brandMock.createProfile(user, {
    setup_step: BrandSetupStep.ConnectAccounts,
    social_accounts: connectionIds.map((connection_id) => ({ connection_id })),
  }).profile;
}

const isoDay = (offsetDays: number) => new Date(Date.now() + offsetDays * DAY).toISOString();
const year = new Date().getFullYear();

/** A seeded campaign built from a brief, the way D07 → D08 → D09 would have built it. */
function seededCampaign(
  brandId: string,
  fields: {
    title: string;
    product_id: string | null;
    brief: string;
    status: CampaignStatus;
    starts_on: string | null;
    ends_on: string | null;
    budget_max: number;
    updated_days_ago: number;
  },
): Omit<Campaign, "discovery_running"> & { discovery_running: boolean } {
  const reading = readBrief(fields.brief, { platforms: [], deliverables: [] });
  const confirmed = fields.status !== CampaignStatus.Parsed;
  const updated = isoDay(-fields.updated_days_ago);
  return {
    id: `seed-${fields.title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`,
    brand_profile_id: brandId,
    status: fields.status,
    step: confirmed ? CampaignStep.Shortlist : CampaignStep.CheckBrief,
    title: fields.title,
    product_id: fields.product_id,
    raw_brief: fields.brief,
    objective: reading.objective,
    budget_min: null,
    budget_max: fields.budget_max,
    currency: "INR",
    starts_on: fields.starts_on,
    ends_on: fields.ends_on,
    preferred_platforms: reading.requirements.platforms,
    content_formats: reading.requirements.content_types,
    requirements: { ...reading.requirements, confirmed_at: confirmed ? updated : null },
    extraction: reading.extraction,
    parser_version: campaignMock.PARSER_VERSION,
    parsed_at: updated,
    confirmed_at: confirmed ? updated : null,
    discovery_policy: confirmed
      ? { mode: DiscoveryMode.Adjacent, enable_fairness_rerank: true, novelty_weight: 0.2, diversity_lambda: 0.25 }
      : null,
    is_discoverable: true,
    competitor_policies: [],
    discovery_running: false,
    published_at: confirmed ? updated : null,
    updated_at: updated,
  };
}

function seedLive(user: string) {
  const profile = connectSeeded(user, "aurum.foods");
  brandMock.updateProfile(user, profile.id, {
    setup_step: BrandSetupStep.Company,
    profile: {
      industry: "food_beverage",
      city: "Mumbai, Maharashtra",
      contact_name: "Aarav Mehta",
      contact_email: "aarav@aurumfoods.in",
    },
  });
  const withProducts = brandMock.updateProfile(user, profile.id, {
    setup_step: BrandSetupStep.Products,
    products: [
      { name: "Aurum Gifting Box", category: "snacks", price_inr: 1299, status: BrandProductStatus.Active },
      { name: "Millet Munchies — Ragi Chips", category: "snacks", price_inr: 99, status: BrandProductStatus.Active },
      { name: "Jowar Puffs", category: "snacks", price_inr: 79, status: BrandProductStatus.Active },
    ],
  })!;
  brandMock.updateProfile(user, profile.id, { setup_step: BrandSetupStep.Complete, draft: true, publish: true });
  const productId = (name: string) => withProducts.products.find((product) => product.name === name)?.id ?? null;

  const campaigns: [ReturnType<typeof seededCampaign>, campaignMock.SeedFunnel][] = [
    [
      seededCampaign(profile.id, {
        title: "Millet Munchies — Diwali",
        product_id: productId("Aurum Gifting Box"),
        brief:
          "We're launching our Diwali gifting box. Looking for Maharashtra food creators who can do one Reel plus a couple of Stories, 12–26 Oct. Budget around 3 lakh total, max 18k per creator. Must be honest about health — no miracle claims. Marathi or Hindi preferred. 30 days exclusivity against other millet brands.",
        status: CampaignStatus.Published,
        starts_on: `${year}-10-12`,
        ends_on: `${year}-10-26`,
        budget_max: 300_000,
        updated_days_ago: 1,
      }),
      { matched: 200, invited: 6, signed: 2, committed_spend_inr: 51_500 },
    ],
    [
      seededCampaign(profile.id, {
        title: "Ragi chips — always on",
        product_id: productId("Millet Munchies — Ragi Chips"),
        brief:
          "An always-on programme for our ragi chips: food and fitness creators across India post one Reel a month showing the chips in a real snack moment. Max 12k per creator. English or Hindi. No miracle claims.",
        status: CampaignStatus.Published,
        starts_on: `${year}-08-01`,
        ends_on: null,
        budget_max: 60_000,
        updated_days_ago: 4,
      }),
      { matched: 147, invited: 9, signed: 2, committed_spend_inr: 22_000 },
    ],
    [
      seededCampaign(profile.id, {
        title: "Jowar relaunch",
        product_id: productId("Jowar Puffs"),
        brief:
          "Relaunching Jowar Puffs with a new recipe. We want Pune and Mumbai creators, ideally parents, to show it as an after-school snack. Budget 1.2 lakh. Stories and a Reel each.",
        status: CampaignStatus.Parsed,
        starts_on: null,
        ends_on: null,
        budget_max: 120_000,
        updated_days_ago: 6,
      }),
      { matched: 0, invited: 0, signed: 0, committed_spend_inr: 0 },
    ],
    [
      seededCampaign(profile.id, {
        title: "Monsoon snack box",
        product_id: productId("Millet Munchies — Ragi Chips"),
        brief:
          "Monsoon snack box for Mumbai food creators, one Reel each, 1–20 August. Budget 80k, max 10k per creator. English or Marathi.",
        status: CampaignStatus.Closed,
        starts_on: `${year}-08-01`,
        ends_on: `${year}-08-20`,
        budget_max: 80_000,
        updated_days_ago: 50,
      }),
      { matched: 164, invited: 8, signed: 4, committed_spend_inr: 74_000 },
    ],
  ];
  for (const [campaign, funnel] of campaigns) campaignMock.seedCampaign(user, { ...campaign, funnel });

  campaignMock.seedActivity(user, {
    pending: [
      {
        id: "seed-meera",
        kind: "APPLICATION",
        title: "Meera Iyer applied — ₹9,000",
        detail: "via your wall open call · 5h ago · ranked 1st",
        campaign_id: campaigns[0][0].id,
        creator_name: "Meera Iyer",
        match: 0.84,
      },
      {
        id: "seed-sneha",
        kind: "DRAFT",
        title: "Sneha Kulkarni's Reel draft is due for review",
        detail: "signed ₹14,500 · due today · 2 Stories to follow",
        campaign_id: campaigns[0][0].id,
        creator_name: "Sneha Kulkarni",
        match: 0.75,
      },
      {
        id: "seed-priya",
        kind: "CAPTION",
        title: "Priya Nair sent her Reel caption for approval",
        detail: "agreement v1 · ₹18,000 · goes live Thu 15 Oct",
        campaign_id: campaigns[0][0].id,
        creator_name: "Priya Nair",
        match: 0.78,
      },
    ],
    quarter: {
      median_cpm_inr: 294,
      completed_collaborations: 4,
      invitations_accepted: 0.67,
      best_views: 61_200,
      best_views_label: "views on Priya's Reel, the best so far",
    },
  });
}

/** Called before GET /brands/me: seeds a review account the first time it opens in a browser. */
export function seedBrandProfile(user: string, email: string | null) {
  if (!email || brandMock.profileIdFor(user)) return;
  if (email === SEEDED_BRAND_EMAILS.connected) connectSeeded(user, "greenleaf.snacks");
  if (email === SEEDED_BRAND_EMAILS.live) seedLive(user);
}
