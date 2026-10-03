import axios, { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { beforeEach, expect, it, vi } from "vitest";

import { useAuthStore } from "@/features/auth/authStore";
import { bootstrapSession } from "@/features/auth/session";
import { api } from "@/services/apiClient";
import { authService } from "@/services/Auth/authService";

const user = { id: "1", email: "test@example.com", roles: ["CREATOR" as const], is_active: true };
const tokens = { access_token: "old", token_type: "bearer" as const, expires_in: 1800 };

function unauthorized() {
  return new AxiosError("unauthorized", "401", undefined, undefined, {
    status: 401,
  } as AxiosResponse);
}

beforeEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  useAuthStore.getState().clearSession();
});

it("keeps tokens out of web storage", () => {
  useAuthStore.getState().signIn({ user, tokens });
  expect(useAuthStore.getState().accessToken).toBe("old");
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});

it("restores a session on startup from the refresh cookie", async () => {
  useAuthStore.setState({ status: "loading" });
  const refresh = vi
    .spyOn(axios, "post")
    .mockResolvedValue({ data: { ...tokens, access_token: "new" } });
  vi.spyOn(authService, "me").mockResolvedValue({ data: user } as AxiosResponse);

  await bootstrapSession();

  expect(refresh).toHaveBeenCalledWith(expect.stringMatching(/\/auth\/refresh$/), undefined, {
    withCredentials: true,
  });
  expect(useAuthStore.getState()).toMatchObject({
    status: "authenticated",
    accessToken: "new",
    user,
  });
});

it("is anonymous on startup when there is no valid refresh cookie", async () => {
  useAuthStore.setState({ status: "loading" });
  vi.spyOn(axios, "post").mockRejectedValue(unauthorized());
  const me = vi.spyOn(authService, "me");

  await bootstrapSession();

  expect(me).not.toHaveBeenCalled();
  expect(useAuthStore.getState().status).toBe("anonymous");
});

it("clears the session when me rejects after a refresh", async () => {
  useAuthStore.setState({ status: "loading" });
  vi.spyOn(axios, "post").mockResolvedValue({ data: tokens });
  vi.spyOn(authService, "me").mockRejectedValue(unauthorized());

  await bootstrapSession();

  expect(useAuthStore.getState()).toMatchObject({ status: "anonymous", accessToken: null });
});

it("shares one refresh across concurrent 401s and replays with the new token", async () => {
  useAuthStore.getState().signIn({ user, tokens });
  const refresh = vi.spyOn(axios, "post").mockImplementation(async () => {
    await new Promise((resolve) => setTimeout(resolve, 10));
    return { data: { ...tokens, access_token: "new" } };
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
  expect(useAuthStore.getState().accessToken).toBe("new");
});

it("sends credentials so the browser attaches the refresh cookie", () => {
  expect(api.defaults.withCredentials).toBe(true);
});
