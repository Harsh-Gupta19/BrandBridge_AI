import axios, { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { beforeEach, expect, it, vi } from "vitest";

import { authStorage } from "@/features/auth/authStorage";
import { useAuthStore } from "@/features/auth/authStore";
import { bootstrapSession } from "@/features/auth/session";
import { api } from "@/services/apiClient";
import { authService } from "@/services/Auth/authService";

const user = { id: "1", email: "test@example.com", roles: ["CREATOR" as const], is_active: true };
const tokens = {
  access_token: "old",
  refresh_token: "refresh",
  token_type: "bearer" as const,
  expires_in: 1800,
};

beforeEach(() => {
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
});

it("ignores an obsolete stored session", () => {
  localStorage.setItem("brandbridge.session", JSON.stringify({ user: { id: "1" } }));
  expect(authStorage.read()).toBeNull();
});

it("validates stored users with me and clears rejected sessions", async () => {
  useAuthStore.getState().signIn({ user, tokens }, true);
  useAuthStore.setState({ status: "loading" });
  vi.spyOn(authService, "me").mockRejectedValue(
    new AxiosError("unauthorized", "401", undefined, undefined, { status: 401 } as AxiosResponse),
  );
  await bootstrapSession();
  expect(useAuthStore.getState().status).toBe("anonymous");
  expect(authStorage.read()).toBeNull();
});

it("shares one refresh across concurrent 401s and replays with the new token", async () => {
  useAuthStore.getState().signIn({ user, tokens }, true);
  const refresh = vi.spyOn(axios, "post").mockImplementation(async () => {
    await new Promise((resolve) => setTimeout(resolve, 10));
    return { data: { ...tokens, access_token: "new", refresh_token: "new-refresh" } };
  });
  const adapter = vi.fn(async (config) => {
    if (config.headers.Authorization !== "Bearer new") {
      throw new AxiosError("unauthorized", "401", config, undefined, {
        status: 401,
        data: {},
        headers: new AxiosHeaders(),
        config,
        statusText: "Unauthorized",
      });
    }
    return { status: 200, data: user, headers: new AxiosHeaders(), config, statusText: "OK" };
  });
  await Promise.all([api.get("/auth/me", { adapter }), api.get("/auth/me", { adapter })]);
  expect(refresh).toHaveBeenCalledTimes(1);
  expect(adapter).toHaveBeenCalledTimes(4);
  expect(authStorage.read()?.refreshToken).toBe("new-refresh");
});
