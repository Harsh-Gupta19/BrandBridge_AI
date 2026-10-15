import { render, screen } from "@testing-library/react";
import type { AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/features/auth/authStore";
import { HomePage } from "@/pages/dashboard/home/HomePage";
import { brandService } from "@/services/Brands/brandService";
import type { BrandProfile } from "@/services/Brands/types";
import { creatorService } from "@/services/Creators/creatorService";
import {
  type CreatorProfile,
  CreatorProfileStatus,
  CreatorSetupSection,
  CreatorSetupStep,
  SectionStatus,
} from "@/services/Creators/types";

import { brandFixture } from "./fixtures/brandProfile";
import { accountFixture, profileFixture } from "./fixtures/creatorProfile";

function signInAs(roles: ("CREATOR" | "BRAND")[]) {
  useAuthStore.getState().signIn({
    user: { id: "1", email: "priya.nair@example.com", roles, is_active: true },
    tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
  });
}

function mockProfile(profile: CreatorProfile | null) {
  return vi.spyOn(creatorService, "getMine").mockResolvedValue({
    data: profile,
    status: profile ? 200 : 404,
  } as AxiosResponse<CreatorProfile | null>);
}

function mockBrand(profile: BrandProfile | null) {
  return vi.spyOn(brandService, "getMine").mockResolvedValue({
    data: profile,
    status: profile ? 200 : 404,
  } as AxiosResponse<BrandProfile | null>);
}

function renderHome() {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <HomePage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
});

describe("HomePage (setup hub)", () => {
  it("shows both profiles to someone with both roles, creator not started", async () => {
    signInAs(["CREATOR", "BRAND"]);
    const getMine = mockProfile(null);
    const getBrand = mockBrand(null);
    renderHome();

    expect(
      screen.getByRole("heading", { name: "Two profiles, set up in any order" }),
    ).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Start creator setup/ })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Start brand setup/ })).toBeInTheDocument();
    expect(getMine).toHaveBeenCalledTimes(1);
    expect(getBrand).toHaveBeenCalledTimes(1);
  });

  it("marks the next section of an unfinished creator profile", async () => {
    signInAs(["CREATOR"]);
    mockProfile(
      profileFixture({
        social_accounts: [accountFixture()],
        setup_step: CreatorSetupStep.RatesAvailability,
        completeness: {
          score: 0.5,
          publish_threshold: 0.6,
          sections: [
            { section: CreatorSetupSection.Connect, status: SectionStatus.Done, weight: 0.2 },
            { section: CreatorSetupSection.Profile, status: SectionStatus.Done, weight: 0.3 },
            { section: CreatorSetupSection.Rates, status: SectionStatus.NotStarted, weight: 0.3 },
            { section: CreatorSetupSection.Values, status: SectionStatus.NotStarted, weight: 0.2 },
          ],
        },
      }),
    );
    renderHome();

    expect(
      await screen.findByRole("button", { name: /Continue creator setup/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("50%")).toBeInTheDocument();
    const next = screen.getByText("Next").closest("a");
    expect(next).toHaveAttribute("href", "/dashboard/setup/creator/rates");
    expect(screen.queryByRole("button", { name: /Start brand setup/ })).not.toBeInTheDocument();
  });

  it("offers a review once the creator profile is published", async () => {
    signInAs(["CREATOR"]);
    mockProfile(profileFixture({ status: CreatorProfileStatus.Published }));
    renderHome();

    expect(await screen.findByRole("button", { name: /Review your profile/ })).toBeInTheDocument();
    expect(screen.getByText("Published")).toBeInTheDocument();
  });

  it("resumes an unfinished brand profile at its next step", async () => {
    signInAs(["BRAND"]);
    mockBrand(brandFixture());
    renderHome();

    expect(await screen.findByRole("button", { name: /Continue brand setup/ })).toBeInTheDocument();
    expect(screen.getByText("Aurum Foods — brand profile")).toBeInTheDocument();
    expect(screen.getByText("15%")).toBeInTheDocument();
    const next = screen.getByText("Next").closest("a");
    expect(next).toHaveAttribute("href", "/dashboard/setup/brand/company");
  });
});
