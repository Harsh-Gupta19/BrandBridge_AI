import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ConnectPhase,
  connectPercent,
  type ConnectState,
  oauthRedirectUri,
} from "@/features/social/useSocialConnect";
import * as creatorMock from "@/mocks/creatorMock";
import { CreatorSetupStep } from "@/services/Creators/types";
import { Platform, ProfileKind } from "@/services/Social/types";
import { ConnectionMode, ConnectionStage } from "@/services/Integrations/types";

const state = (overrides: Partial<ConnectState>): ConnectState => ({
  phase: ConnectPhase.Connecting,
  stage: ConnectionStage.ReadingPosts,
  progress: 0,
  message: null,
  postsRead: 0,
  postsTotal: 0,
  error: null,
  preview: null,
  signInUrl: null,
  ...overrides,
});

describe("connectPercent", () => {
  it("follows the server's progress and keeps the last stretch for saving", () => {
    expect(connectPercent(state({ progress: 0 }))).toBe(4);
    expect(connectPercent(state({ progress: 50 }))).toBe(45);
    expect(connectPercent(state({ progress: 100 }))).toBe(90);
    expect(connectPercent(state({ phase: ConnectPhase.Saving, progress: 100 }))).toBe(95);
    expect(connectPercent(state({ phase: ConnectPhase.Done }))).toBe(100);
  });
});

describe("oauthRedirectUri", () => {
  it("comes back to the connect dialog on the site in use", () => {
    expect(oauthRedirectUri(Platform.YouTube, "http://localhost:5173")).toBe(
      "http://localhost:5173/dashboard/setup/creator/accounts/connect/youtube",
    );
    expect(oauthRedirectUri(Platform.Instagram, "https://brandbridge-ai.com")).toBe(
      "https://brandbridge-ai.com/dashboard/setup/creator/accounts/connect/instagram",
    );
  });

  it("brings brands back to the brand connect dialog", () => {
    expect(oauthRedirectUri(Platform.YouTube, "http://localhost:5173", ProfileKind.Brand)).toBe(
      "http://localhost:5173/dashboard/setup/brand/accounts/connect/youtube",
    );
  });
});

describe("creator mock: connections are saved by id", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers();
  });
  afterEach(() => vi.useRealTimers());

  it("refuses an unfinished connection, then saves the account and its posts", () => {
    const user = "user-1";
    const connection = creatorMock.startConnection(Platform.Bluesky, {
      handle: "@priya.bsky.social",
      mode: ConnectionMode.PublicLookup,
      profile_kind: ProfileKind.Creator,
      profile_id: null,
    });
    expect(connection.stage).toBe(ConnectionStage.ReadingProfile);

    const body = {
      setup_step: CreatorSetupStep.ConnectAccounts,
      social_accounts: [{ connection_id: connection.id }],
    };
    expect(() => creatorMock.createProfile(user, body)).toThrow(creatorMock.MockConflict);

    vi.advanceTimersByTime(10_000);
    expect(creatorMock.getConnection(connection.id)?.stage).toBe(ConnectionStage.Done);

    const { profile, created } = creatorMock.createProfile(user, body);
    expect(created).toBe(true);
    expect(profile.social_accounts).toHaveLength(1);
    expect(profile.field_sources.display_name).toBe(Platform.Bluesky);
    expect(profile.setup_step).toBe(CreatorSetupStep.FirstSync);

    const page = creatorMock.listContent(user, profile.id, { limit: 5 });
    expect(page?.total).toBe(30);
    expect(page?.items).toHaveLength(5);
    // Bluesky shares likes and replies but not views.
    expect(page?.items[0].view_count).toBeNull();
    expect(page?.items[0].like_count).toBeGreaterThan(0);

    // A second POST updates the same profile instead of failing.
    const again = creatorMock.createProfile(user, { setup_step: CreatorSetupStep.FirstSync });
    expect(again.created).toBe(false);
    expect(again.profile.id).toBe(profile.id);
  });

  it("marks a cancelled connection", () => {
    const connection = creatorMock.startConnection(Platform.YouTube, {
      handle: "priyacooks",
      mode: ConnectionMode.OAuth,
      profile_kind: ProfileKind.Creator,
      profile_id: null,
    });
    expect(creatorMock.cancelConnection(connection.id)?.stage).toBe(ConnectionStage.Cancelled);
  });
});
