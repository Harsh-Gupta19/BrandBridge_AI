import { describe, expect, it } from "vitest";

import {
  bundleRows,
  createRatesSchema,
  type RatesFormValues,
  takesPaidWork,
} from "@/pages/dashboard/creator-setup/rates/ratesForm";
import {
  CollaborationType,
  ContentType,
  type RateCardItem,
  RateFormat,
} from "@/services/Creators/types";
import { Platform } from "@/services/Social/types";

const reel = (overrides: Partial<RateCardItem> = {}): RateCardItem => ({
  format: RateFormat.InstagramReel,
  platform: Platform.Instagram,
  content_type: ContentType.Reel,
  label: null,
  offered: true,
  rate_amount: null,
  is_negotiable: true,
  usage_days: 30,
  ...overrides,
});

const values = (overrides: Partial<RatesFormValues>): RatesFormValues => ({
  min_rate_inr: 5000,
  max_campaigns_month: 4,
  responds_within_hours: 24,
  collaboration_types: [],
  rates: [reel()],
  bundles: [],
  availability: [],
  is_paused: false,
  ...overrides,
});

const issues = (input: RatesFormValues) => {
  const result = createRatesSchema().safeParse(input);
  return result.success ? [] : result.error.issues.map((issue) => issue.path.join("."));
};

describe("rates form", () => {
  it("needs prices only when Paid is ticked", () => {
    expect(takesPaidWork([CollaborationType.Barter])).toBe(false);
    expect(issues(values({ collaboration_types: [CollaborationType.Barter] }))).toEqual([]);
    expect(issues(values({ collaboration_types: [CollaborationType.Paid] }))).toEqual([
      "rates.0.rate_amount",
      "rates.root",
    ]);
    expect(
      issues(
        values({
          collaboration_types: [CollaborationType.Paid],
          rates: [reel({ rate_amount: 12000 })],
        }),
      ),
    ).toEqual([]);
  });

  it("still asks for a collaboration type", () => {
    expect(issues(values({ collaboration_types: [] }))).toEqual(["collaboration_types"]);
  });

  it("lets a bundle use an offered format before it has a price", () => {
    const rows = bundleRows([reel(), reel({ format: RateFormat.InstagramLive, offered: false })]);
    expect(rows).toEqual([
      {
        key: RateFormat.InstagramReel,
        label: expect.any(String),
        platform: Platform.Instagram,
        amount: null,
      },
    ]);
  });
});
