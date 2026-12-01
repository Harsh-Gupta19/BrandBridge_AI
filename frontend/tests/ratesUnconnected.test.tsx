import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CreatorSetupContextValue } from "@/features/creators/setup/useCreatorSetup";
import { RatesAvailabilityPage } from "@/pages/dashboard/creator-setup/rates/RatesAvailabilityPage";
import { creatorService } from "@/services/Creators/creatorService";
import {
  ContentType,
  type CreatorProfile,
  CreatorSetupStep,
  Platform,
  RateFormat,
  type RateCardItem,
} from "@/services/Creators/types";

import { accountFixture, profileFixture } from "./fixtures/creatorProfile";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

const saved = (format: RateFormat, platform: Platform, content_type: ContentType, amount: number): RateCardItem => ({
  format,
  platform,
  content_type,
  label: null,
  offered: true,
  rate_amount: amount,
  is_negotiable: true,
  usage_days: 30,
});

// Aditi: only Instagram is connected; her YouTube Video 19,000 and Short 11,000 still price
// her deliverables, and her Story 8,100 is a row of its own.
const aditi = (): CreatorProfile =>
  profileFixture({
    display_name: "Aditi Bhatia",
    setup_step: CreatorSetupStep.RatesAvailability,
    social_accounts: [accountFixture(Platform.Instagram)],
    preferences: {
      ...profileFixture().preferences,
      min_rate_inr: 6300,
      max_campaigns_month: 4,
      responds_within_hours: 24,
    },
    rate_card: [
      saved(RateFormat.InstagramReel, Platform.Instagram, ContentType.Reel, 28000),
      saved(RateFormat.InstagramPostAndStory, Platform.Instagram, ContentType.Post, 17000),
      saved(RateFormat.InstagramStory, Platform.Instagram, ContentType.Story, 8100),
      saved(RateFormat.YouTubeLongForm, Platform.YouTube, ContentType.Video, 19000),
      saved(RateFormat.YouTubeShorts, Platform.YouTube, ContentType.Short, 11000),
    ],
  });

function open(profile: CreatorProfile) {
  const context: CreatorSetupContextValue = {
    profile,
    step: CreatorSetupStep.RatesAvailability,
    setProfile: vi.fn(),
    reload: vi.fn(),
    goToStep: vi.fn(),
  };
  return render(
    <MemoryRouter initialEntries={["/rates"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route element={<Outlet context={context} />}>
          <Route path="/rates" element={<RatesAvailabilityPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe("B06 rates on a platform that is not connected (decision of 1 Dec 2026)", () => {
  it("lists them greyed out with a note, keeps them editable and saves them", async () => {
    const update = vi.spyOn(creatorService, "update").mockResolvedValue(response(aditi()));
    const user = userEvent.setup();
    open(aditi());

    expect(screen.getByText("YouTube not connected · still counted in your prices")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Connect YouTube" })).toBeInTheDocument();
    const video = screen.getByRole("textbox", { name: "Rate for Dedicated long-form video" });
    expect(video).toHaveValue("19000");
    expect(video).toBeEnabled();
    expect(screen.getByRole("textbox", { name: "Rate for Shorts" })).toHaveValue("11000");
    // The Story is its own row, beside the static post.
    expect(screen.getByRole("textbox", { name: "Rate for Story" })).toHaveValue("8100");
    expect(screen.getByRole("textbox", { name: "Rate for Static post" })).toHaveValue("17000");

    await user.clear(video);
    await user.type(video, "20000");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));

    await waitFor(() => expect(update).toHaveBeenCalled());
    const items = update.mock.calls[0][2].rate_card?.items ?? [];
    const amount = (format: RateFormat) =>
      items.find((item) => item.format === format && item.offered)?.rate_amount;
    expect(amount(RateFormat.YouTubeLongForm)).toBe(20000);
    expect(amount(RateFormat.YouTubeShorts)).toBe(11000);
    expect(amount(RateFormat.InstagramStory)).toBe(8100);
    expect(amount(RateFormat.InstagramPostAndStory)).toBe(17000);
  });
});
