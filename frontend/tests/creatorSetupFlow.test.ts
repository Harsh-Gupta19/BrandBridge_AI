import { describe, expect, it } from "vitest";

import { applyRange, countDays, toIsoDate } from "@/features/creators/setup/availability";
import { buildRateRows, unconnectedRatePlatforms } from "@/features/creators/setup/catalog";
import {
  isStepUnlocked,
  nextStep,
  pathForStep,
  previousStep,
  resumeStep,
} from "@/features/creators/setup/setupFlow";
import {
  AvailabilityStatus,
  ContentFormat,
  ContentType,
  CreatorSetupStep,
  DataProvenance,
  Platform,
  RateFormat,
  type SocialAccount,
  SocialAccountStatus,
} from "@/services/Creators/types";

import { profileFixture } from "./fixtures/creatorProfile";

const account = (platform: Platform): SocialAccount => ({
  id: platform,
  platform,
  handle: "priya",
  display_name: null,
  profile_url: null,
  account_type: null,
  status: SocialAccountStatus.Verified,
  verified_by_oauth: true,
  data_provenance: DataProvenance.AuthorizedApi,
  permissions: [],
  token_expires_at: null,
  last_synced_at: null,
  metrics: null,
  content_items_count: 30,
});

describe("creator setup flow", () => {
  it("walks the steps in order", () => {
    const profile = profileFixture({ social_accounts: [account(Platform.Instagram)] });
    expect(nextStep(CreatorSetupStep.ConnectAccounts, profile)).toBe(CreatorSetupStep.FirstSync);
    expect(nextStep(CreatorSetupStep.Content, profile)).toBe(CreatorSetupStep.RatesAvailability);
    expect(nextStep(CreatorSetupStep.Review, profile)).toBeNull();
    expect(previousStep(CreatorSetupStep.ConnectAccounts, profile)).toBeNull();
  });

  it("skips First sync for a profile entered by hand", () => {
    const manual = profileFixture();
    expect(nextStep(CreatorSetupStep.ConnectAccounts, manual)).toBe(CreatorSetupStep.Basics);
    expect(previousStep(CreatorSetupStep.Basics, manual)).toBe(CreatorSetupStep.ConnectAccounts);
  });

  it("resumes where the server says", () => {
    expect(resumeStep(null)).toBe(CreatorSetupStep.ConnectAccounts);
    const connected = profileFixture({
      setup_step: CreatorSetupStep.Values,
      social_accounts: [account(Platform.Instagram)],
    });
    expect(pathForStep(resumeStep(connected))).toBe("/dashboard/setup/creator/values");
  });

  it("keeps every step after Connect locked until an account is connected", () => {
    const empty = profileFixture({ setup_step: CreatorSetupStep.Values });
    expect(resumeStep(empty)).toBe(CreatorSetupStep.ConnectAccounts);
    expect(isStepUnlocked(CreatorSetupStep.ConnectAccounts, empty)).toBe(true);
    expect(isStepUnlocked(CreatorSetupStep.Basics, empty)).toBe(false);
    expect(isStepUnlocked(CreatorSetupStep.RatesAvailability, null)).toBe(false);
    const connected = profileFixture({ social_accounts: [account(Platform.Bluesky)] });
    expect(isStepUnlocked(CreatorSetupStep.RatesAvailability, connected)).toBe(true);
  });
});

describe("rate rows", () => {
  it("prices connected platforms, a Story apart from the static post, and own formats", () => {
    const rows = buildRateRows(
      profileFixture({
        social_accounts: [account(Platform.Instagram), account(Platform.YouTube)],
        content_formats: [ContentFormat.InstagramStory, ContentFormat.YouTubeShorts],
        custom_formats: ["Recipe e-book"],
      }),
    );
    const formats = rows.map((row) => row.format);

    expect(formats).not.toContain(RateFormat.BlueskyPost);
    expect(rows.find((row) => row.format === RateFormat.InstagramStory)?.offered).toBe(true);
    expect(rows.find((row) => row.format === RateFormat.InstagramPostAndStory)?.offered).toBe(false);
    expect(rows.find((row) => row.format === RateFormat.YouTubeShorts)?.offered).toBe(true);
    expect(rows.find((row) => row.format === RateFormat.YouTubeLongForm)?.offered).toBe(false);
    expect(rows.find((row) => row.format === RateFormat.Custom)?.label).toBe("Recipe e-book");
  });

  it("keeps every saved rate, also on a platform that is not connected (Aditi's YouTube)", () => {
    const saved = (format: RateFormat, platform: Platform, content_type: ContentType, amount: number) => ({
      format,
      platform,
      content_type,
      label: null,
      offered: true,
      rate_amount: amount,
      is_negotiable: true,
      usage_days: null,
    });
    const profile = profileFixture({
      social_accounts: [account(Platform.Instagram)],
      rate_card: [
        saved(RateFormat.InstagramPostAndStory, Platform.Instagram, ContentType.Post, 17000),
        saved(RateFormat.InstagramStory, Platform.Instagram, ContentType.Story, 8100),
        saved(RateFormat.YouTubeLongForm, Platform.YouTube, ContentType.Video, 19000),
        saved(RateFormat.YouTubeShorts, Platform.YouTube, ContentType.Short, 11000),
      ],
    });
    const rows = buildRateRows(profile);
    const amount = (format: RateFormat) => rows.find((row) => row.format === format)?.rate_amount;

    expect(amount(RateFormat.YouTubeLongForm)).toBe(19000);
    expect(amount(RateFormat.YouTubeShorts)).toBe(11000);
    expect(amount(RateFormat.InstagramStory)).toBe(8100);
    expect(amount(RateFormat.InstagramPostAndStory)).toBe(17000);
    // Only the saved YouTube rows: no unpriced YouTube formats are added for an unconnected platform.
    expect(rows.filter((row) => row.platform === Platform.YouTube)).toHaveLength(2);
    expect([...unconnectedRatePlatforms(profile)]).toEqual([Platform.YouTube]);
  });
});

describe("availability", () => {
  const day = (iso: string) => new Date(`${iso}T00:00:00`);

  it("paints ranges on one calendar, newest wins", () => {
    let ranges = applyRange([], day("2026-10-20"), day("2026-10-30"), AvailabilityStatus.Available);
    ranges = applyRange(
      ranges,
      day("2026-10-25"),
      day("2026-10-23"),
      AvailabilityStatus.Unavailable,
    );

    expect(ranges).toEqual([
      {
        start_date: "2026-10-20",
        end_date: "2026-10-22",
        status: AvailabilityStatus.Available,
        notes: null,
      },
      {
        start_date: "2026-10-23",
        end_date: "2026-10-25",
        status: AvailabilityStatus.Unavailable,
        notes: null,
      },
      {
        start_date: "2026-10-26",
        end_date: "2026-10-30",
        status: AvailabilityStatus.Available,
        notes: null,
      },
    ]);
    expect(countDays(ranges, AvailabilityStatus.Available)).toBe(8);
  });

  it("joins neighbouring days with the same status", () => {
    let ranges = applyRange(
      [],
      day("2026-11-01"),
      day("2026-11-02"),
      AvailabilityStatus.Unavailable,
    );
    ranges = applyRange(
      ranges,
      day("2026-11-03"),
      day("2026-11-03"),
      AvailabilityStatus.Unavailable,
    );
    expect(ranges).toHaveLength(1);
    expect(ranges[0].end_date).toBe(toIsoDate(day("2026-11-03")));
  });
});
