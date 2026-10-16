import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  isBrandProfileComplete,
  missingCompanyFields,
  isBrandStepUnlocked,
  nextBrandStep,
  previousBrandStep,
  resumeBrandStep,
} from "@/features/brands/setup/brandSetupFlow";
import { exampleBrief, isCampaignStepUnlocked, wordCount } from "@/features/campaigns/campaignFlow";
import * as brandMock from "@/mocks/brandMock";
import * as campaignMock from "@/mocks/campaignMock";
import * as connectionMock from "@/mocks/connectionMock";
import { BrandProductStatus, BrandSetupStep } from "@/services/Brands/types";
import {
  CampaignStatus,
  CampaignStep,
  CompetitorAction,
  CompetitorAssociation,
  Deliverable,
  DiscoveryMode,
} from "@/services/Campaigns/types";
import { brandOAuthRedirectUri, oauthRedirectUri } from "@/features/creators/setup/useSocialConnect";
import { Platform, SocialAccountStatus } from "@/services/Creators/types";
import { ConnectionMode, ConnectionStage, ProfileKind } from "@/services/Integrations/types";

import { brandFixture } from "./fixtures/brandProfile";

const BRIEF =
  "We're launching a jaggery ragi chips box for Diwali and want 3–4 food creators in Mumbai and Pune to make a Reel and two Stories each, 20 to 30 October. Budget ₹2–3 lakh. Audience 25–40, English and Hindi. At least 20k followers. No creators who worked with Haldiram's this year.";

/** Company details and one product: a complete profile, so campaigns can be created. */
function completeBrandProfile(user: string, id: string) {
  brandMock.updateProfile(user, id, {
    setup_step: BrandSetupStep.Company,
    profile: {
      brand_name: "Aurum Foods",
      industry: "food_beverage",
      website_url: "aurumfoods.in",
      city: "Mumbai, Maharashtra",
      description: "Millet snacks",
      contact_name: "Priya Shah",
      contact_email: "hello@aurumfoods.in",
    },
  });
  return brandMock.updateProfile(user, id, {
    setup_step: BrandSetupStep.Products,
    products: [
      { name: "Ragi chips", category: "snacks", price_inr: 99, status: BrandProductStatus.Active },
    ],
  })!;
}

function finishedBrandConnection(platform: Platform, handle: string) {
  const connection = connectionMock.startConnection(platform, {
    handle,
    mode: platform === Platform.Bluesky ? ConnectionMode.PublicLookup : ConnectionMode.OAuth,
    creator_id: null,
    profile_kind: ProfileKind.Brand,
    profile_id: null,
  });
  vi.advanceTimersByTime(10_000);
  return connection.id;
}

describe("brand setup flow", () => {
  it("skips What we found when no account is connected", () => {
    const manual = brandFixture({ social_accounts: [] });
    expect(nextBrandStep(BrandSetupStep.ConnectAccounts, manual)).toBe(BrandSetupStep.Company);
    expect(previousBrandStep(BrandSetupStep.Company, manual)).toBe(BrandSetupStep.ConnectAccounts);
    expect(isBrandStepUnlocked(BrandSetupStep.WhatWeFound, manual)).toBe(false);
  });

  it("opens later steps once a profile exists, even without an account", () => {
    expect(isBrandStepUnlocked(BrandSetupStep.Company, null)).toBe(false);
    expect(isBrandStepUnlocked(BrandSetupStep.Company, brandFixture())).toBe(true);
    expect(resumeBrandStep(null)).toBe(BrandSetupStep.ConnectAccounts);
    expect(resumeBrandStep(brandFixture({ setup_step: BrandSetupStep.Products }))).toBe(
      BrandSetupStep.Products,
    );
  });
});

describe("brand sign-in return", () => {
  it("brings brands back to the brand connect dialog, creators to theirs", () => {
    expect(brandOAuthRedirectUri(Platform.YouTube, "http://localhost:5173")).toBe(
      "http://localhost:5173/dashboard/setup/brand/accounts/connect/youtube",
    );
    // The creator's return URL is unchanged.
    expect(oauthRedirectUri(Platform.YouTube, "http://localhost:5173")).toBe(
      "http://localhost:5173/dashboard/setup/creator/accounts/connect/youtube",
    );
  });
});

describe("brand mock: connect, prefill and progressive saves", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers();
  });
  afterEach(() => vi.useRealTimers());

  it("prefills empty fields Instagram first and keeps what the brand typed", () => {
    const user = "brand-user";
    // A brand connection reads the profile only: no posts.
    const instagram = finishedBrandConnection(Platform.Instagram, "aurumfoods");
    expect(connectionMock.getConnection(instagram)?.stage).toBe(ConnectionStage.Done);
    expect(connectionMock.getConnection(instagram)?.posts_total).toBe(0);

    const { profile, created } = brandMock.createProfile(user, {
      setup_step: BrandSetupStep.ConnectAccounts,
      social_accounts: [{ connection_id: instagram }],
    });
    expect(created).toBe(true);
    expect(profile.brand_name).toBe("Aurumfoods");
    expect(profile.field_sources.brand_name).toBe(Platform.Instagram);
    expect(profile.social_accounts[0].content_items_count).toBe(0);
    expect(profile.setup_step).toBe(BrandSetupStep.WhatWeFound);

    // The brand types its own description; YouTube then fills only what is still empty.
    brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Company,
      draft: true,
      profile: { description: "Our own words" },
    });
    const youtube = finishedBrandConnection(Platform.YouTube, "aurumfoods");
    const after = brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.ConnectAccounts,
      social_accounts: [{ connection_id: youtube }],
    })!;
    expect(after.description).toBe("Our own words");
    expect(after.field_sources.description).toBe("BRAND");
    expect(after.field_sources.country_code).toBe(Platform.YouTube);
    expect(after.field_sources.brand_name).toBe(Platform.Instagram);

    const found = brandMock.getFound(user)!;
    expect(found.fields.find((f) => f.field === "description")?.kept_yours).toBe(true);
    expect(found.remaining).toEqual(
      expect.arrayContaining(["industry", "city", "contact", "products"]),
    );
  });

  it("refuses a connection started for a creator", () => {
    const connection = connectionMock.startConnection(Platform.Bluesky, {
      handle: "priya.bsky.social",
      mode: ConnectionMode.PublicLookup,
      creator_id: null,
      profile_kind: ProfileKind.Creator,
      profile_id: null,
    });
    vi.advanceTimersByTime(10_000);
    expect(() =>
      brandMock.createProfile("u", {
        setup_step: BrandSetupStep.ConnectAccounts,
        social_accounts: [{ connection_id: connection.id }],
      }),
    ).toThrow(connectionMock.MockConflict);
  });

  it("saves drafts without moving setup on, and publishes only at 60%", () => {
    const user = "brand-user";
    const { profile } = brandMock.createProfile(user, { setup_step: BrandSetupStep.ConnectAccounts });
    // Skipped connecting: straight to Company.
    expect(profile.setup_step).toBe(BrandSetupStep.Company);

    const draft = brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Company,
      draft: true,
      profile: { brand_name: "Aurum Foods", industry: "food_beverage" },
    })!;
    expect(draft.completed_steps).not.toContain(BrandSetupStep.Company);
    expect(draft.setup_step).toBe(BrandSetupStep.Company);

    expect(() =>
      brandMock.updateProfile(user, profile.id, {
        setup_step: BrandSetupStep.Products,
        draft: true,
        publish: true,
      }),
    ).toThrow(/60%/);

    const company = brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Company,
      profile: {
        website_url: "aurumfoods.in",
        city: "Mumbai, Maharashtra",
        description: "Millet snacks",
        contact_email: "hello@aurumfoods.in",
      },
    })!;
    // The contact person is required too.
    expect(isBrandProfileComplete(company)).toBe(false);
    brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Company,
      profile: { contact_name: "Priya Shah" },
    });
    const products = brandMock.updateProfile(user, company.id, {
      setup_step: BrandSetupStep.Products,
      products: [
        { name: "Ragi chips", category: "snacks", price_inr: 99, status: BrandProductStatus.Active },
      ],
    })!;
    // Company 50 % + Products 35 %; no campaign needed, and the profile is complete.
    expect(products.completeness.score).toBeCloseTo(0.85);
    expect(isBrandProfileComplete(products)).toBe(true);
    expect(products.setup_step).toBe(BrandSetupStep.Complete);
    const published = brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Products,
      draft: true,
      publish: true,
    })!;
    expect(published.is_discoverable).toBe(true);
    expect(published.published_at).not.toBeNull();

    // Retiring keeps the row with retired_at.
    const retired = brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Products,
      draft: true,
      products: [{ ...products.products[0], status: BrandProductStatus.Retired }],
    })!;
    expect(retired.products[0].retired_at).not.toBeNull();
  });

  it("keeps brand names unique, ignoring case", () => {
    const first = brandMock.createProfile("a", {
      setup_step: BrandSetupStep.Company,
      profile: { brand_name: "Aurum Foods" },
    });
    expect(first.profile.brand_name).toBe("Aurum Foods");
    expect(() =>
      brandMock.createProfile("b", {
        setup_step: BrandSetupStep.Company,
        profile: { brand_name: "aurum foods" },
      }),
    ).toThrow(/already uses this name/);
  });

  it("adds an Instagram by handle without a tick", () => {
    const { profile } = brandMock.createProfile("u", { setup_step: BrandSetupStep.ConnectAccounts });
    const saved = brandMock.addByHandle("u", profile.id, {
      platform: Platform.Instagram,
      handle: "@aurumfoods",
    })!;
    expect(saved.social_accounts[0].status).toBe(SocialAccountStatus.HandleOnly);
    expect(saved.social_accounts[0].verified_by_oauth).toBe(false);
  });
});

describe("reading a brief", () => {
  it("reads the D07 example brief written around the brand's product and city", () => {
    const reading = campaignMock.readBrief(exampleBrief("Cotton T-shirt", "Pune, Maharashtra"), {
      platforms: [],
      deliverables: [],
    });
    expect(reading.budget_min).toBe(100_000);
    expect(reading.budget_max).toBe(200_000);
    expect(reading.starts_on?.slice(5)).toBe("12-01");
    expect(reading.ends_on?.slice(5)).toBe("12-15");
    expect(reading.requirements.geographies).toEqual(["Pune"]);
    expect(reading.requirements.target_age_min).toBe(18);
    expect(reading.requirements.target_age_max).toBe(35);
    expect(reading.requirements.content_types).toEqual(
      expect.arrayContaining([Deliverable.InstagramReel, Deliverable.InstagramStory]),
    );
  });

  it("extracts typed fields with the words they came from", () => {
    const reading = campaignMock.readBrief(BRIEF, { platforms: [], deliverables: [] });
    expect(reading.budget_min).toBe(200_000);
    expect(reading.budget_max).toBe(300_000);
    expect(reading.starts_on?.slice(5)).toBe("10-20");
    expect(reading.ends_on?.slice(5)).toBe("10-30");
    expect(reading.requirements.content_types).toEqual(
      expect.arrayContaining([Deliverable.InstagramReel, Deliverable.InstagramStory]),
    );
    expect(reading.requirements.platforms).toContain(Platform.Instagram);
    expect(reading.requirements.geographies).toEqual(["Mumbai", "Pune"]);
    expect(reading.requirements.target_age_min).toBe(25);
    expect(reading.requirements.target_age_max).toBe(40);
    expect(reading.requirements.languages).toEqual(["en", "hi"]);
    expect(reading.requirements.min_followers).toBe(20_000);
    expect(reading.competitorIds).toContain("c-haldiram");

    const budget = reading.extraction.find((entry) => entry.field === "budget")!;
    expect(budget.confidence).toBeGreaterThanOrEqual(0.85);
    expect(budget.source_span).toMatch(/₹2–3 lakh/);
  });

  it("marks what it couldn't find for checking", () => {
    const reading = campaignMock.readBrief("Make some nice videos about our snacks for people", {
      platforms: [],
      deliverables: [],
    });
    const budget = reading.extraction.find((entry) => entry.field === "budget")!;
    expect(budget.confidence).toBeLessThan(0.85);
    expect(budget.source_span).toBeNull();
    expect(wordCount("one two  three")).toBe(3);
  });
});

describe("campaign lifecycle", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers();
  });
  afterEach(() => vi.useRealTimers());

  it("refuses a campaign until the brand profile is complete", () => {
    const user = "brand-user";
    brandMock.createProfile(user, { setup_step: BrandSetupStep.ConnectAccounts });
    expect(() =>
      campaignMock.createCampaign(user, {
        step: CampaignStep.Describe,
        describe: {
          title: "Diwali boxes",
          product_id: null,
          raw_brief: BRIEF,
          preferred_platforms: [],
          content_formats: [],
        },
        read_brief: false,
      }),
    ).toThrow(/Finish your brand profile/);
  });

  it("goes DRAFT → PARSED → READY → PUBLISHED", () => {
    const user = "brand-user";
    const { profile } = brandMock.createProfile(user, { setup_step: BrandSetupStep.ConnectAccounts });
    const before = completeBrandProfile(user, profile.id).completeness.score;

    const draft = campaignMock.createCampaign(user, {
      step: CampaignStep.Describe,
      describe: {
        title: "Diwali boxes",
        product_id: null,
        raw_brief: BRIEF,
        preferred_platforms: [],
        content_formats: [],
      },
      read_brief: false,
    });
    expect(draft.status).toBe(CampaignStatus.Draft);
    expect(isCampaignStepUnlocked(CampaignStep.CheckBrief, draft)).toBe(false);
    // Campaigns don't change profile completeness.
    expect(brandMock.getProfile(user)!.completeness.score).toBe(before);

    const parsed = campaignMock.updateCampaign(user, draft.id, {
      step: CampaignStep.Describe,
      describe: {
        title: "Diwali boxes",
        product_id: null,
        raw_brief: BRIEF,
        preferred_platforms: [],
        content_formats: [],
      },
      read_brief: true,
    })!;
    expect(parsed.status).toBe(CampaignStatus.Parsed);
    expect(parsed.step).toBe(CampaignStep.CheckBrief);
    expect(parsed.competitor_policies[0].competitor.brand).toBe("Haldiram's");
    expect(parsed.is_discoverable).toBe(true);
    expect(() =>
      campaignMock.updateCampaign(user, draft.id, { step: CampaignStep.Shortlist, publish: true }),
    ).toThrow(/Confirm the brief/);

    const ready = campaignMock.updateCampaign(user, draft.id, {
      step: CampaignStep.CheckBrief,
      check: {
        title: "Diwali boxes",
        objective: parsed.objective,
        budget_min: parsed.budget_min,
        budget_max: parsed.budget_max,
        starts_on: parsed.starts_on,
        ends_on: parsed.ends_on,
        requirements: parsed.requirements,
        is_discoverable: false,
      },
      // Competitor rules are set while checking the brief (D08).
      competitors: [
        {
          competitor_id: "c-lays",
          association_type: CompetitorAssociation.AnyMention,
          lookback_days: 180,
          action: CompetitorAction.Flag,
        },
      ],
    })!;
    expect(ready.status).toBe(CampaignStatus.Ready);
    expect(ready.is_discoverable).toBe(false);
    expect(ready.competitor_policies.map((p) => p.competitor.id)).toEqual(["c-lays"]);
    expect(ready.confirmed_at).not.toBeNull();

    const published = campaignMock.updateCampaign(user, draft.id, {
      step: CampaignStep.Shortlist,
      discovery: { mode: DiscoveryMode.FreshToVertical, enable_fairness_rerank: true },
      publish: true,
    })!;
    expect(published.status).toBe(CampaignStatus.Published);
    expect(published.discovery_running).toBe(true);
    expect(published.discovery_policy?.novelty_weight).toBeGreaterThan(0.3);
    expect(published.competitor_policies).toHaveLength(1);

    vi.advanceTimersByTime(21_000);
    const list = campaignMock.listCampaigns(user);
    expect(list[0].discovery_running).toBe(false);
    expect(list[0].matched).toBeGreaterThan(0);
    expect(brandMock.profileIdFor(user)).toBe(profile.id);
  });
});

describe("profile completeness", () => {
  it("is complete with only the fields D03 requires (no website or description)", () => {
    const user = "brand-minimal";
    const { profile } = brandMock.createProfile(user, { setup_step: BrandSetupStep.ConnectAccounts });
    const company = brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Company,
      profile: {
        brand_name: "Pet Pals",
        industry: "Pet Care",
        city: "Pune, Maharashtra",
        contact_name: "Asha Rao",
        contact_email: "asha@petpals.in",
      },
    })!;
    expect(missingCompanyFields(company)).toEqual([]);
    const done = brandMock.updateProfile(user, profile.id, {
      setup_step: BrandSetupStep.Products,
      products: [{ name: "Dog treats", category: "Pet Care", price_inr: null, status: BrandProductStatus.Active }],
    })!;
    expect(isBrandProfileComplete(done)).toBe(true);
  });
});
