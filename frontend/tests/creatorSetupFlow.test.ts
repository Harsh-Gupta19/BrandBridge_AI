import { describe, expect, it } from "vitest";

import { applyRange, countDays, toIsoDate } from "@/features/creators/setup/availability";
import { buildRateRows } from "@/features/creators/setup/catalog";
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
  CreatorSetupStep,
  RateFormat,
} from "@/services/Creators/types";
import {
  DataProvenance,
  Platform,
  type SocialAccount,
  SocialAccountStatus,
} from "@/services/Social/types";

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
  it("prices only connected platforms, merges static post and story, and adds own formats", () => {
    const rows = buildRateRows(
      profileFixture({
        social_accounts: [account(Platform.Instagram), account(Platform.YouTube)],
        content_formats: [ContentFormat.InstagramStory, ContentFormat.YouTubeShorts],
        custom_formats: ["Recipe e-book"],
      }),
    );
    const formats = rows.map((row) => row.format);

    expect(formats).not.toContain(RateFormat.BlueskyPost);
    expect(rows.find((row) => row.format === RateFormat.InstagramPostAndStory)?.offered).toBe(true);
    expect(rows.find((row) => row.format === RateFormat.YouTubeShorts)?.offered).toBe(true);
    expect(rows.find((row) => row.format === RateFormat.YouTubeLongForm)?.offered).toBe(false);
    expect(rows.find((row) => row.format === RateFormat.Custom)?.label).toBe("Recipe e-book");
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
