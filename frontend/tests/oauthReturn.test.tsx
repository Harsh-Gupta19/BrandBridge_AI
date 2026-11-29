import { StrictMode } from "react";
import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { OAuthReturn } from "@/features/creators/setup/OAuthReturn";
import { forwardUrl, readOAuthReturn } from "@/features/creators/setup/readOAuthReturn";
import { integrationService } from "@/services/Integrations/integrationService";
import { useAuthStore } from "@/features/auth/authStore";

const callback = (state: string, query = "code=google-code") =>
  readOAuthReturn({
    pathname: "/dashboard/setup/creator/accounts/connect/youtube",
    search: `?state=${state}&${query}`,
  })!;

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("does not intercept dashboard visits or unrecognized callback paths", () => {
  expect(readOAuthReturn({ pathname: "/login", search: "?state=x&code=y" })).toBeNull();
  expect(
    readOAuthReturn({ pathname: "/dashboard/setup/creator/accounts/connect/youtube", search: "" }),
  ).toBeNull();
  expect(
    readOAuthReturn({
      pathname: "/dashboard/setup/creator/accounts/connect/youtube",
      search: "?code=y",
    }),
  ).toBeNull();
});

it("intercepts a brand's return to the brand connect dialog", () => {
  expect(
    readOAuthReturn({
      pathname: "/dashboard/setup/brand/accounts/connect/instagram",
      search: "?state=s&code=c",
    }),
  ).toEqual({ platform: "INSTAGRAM", body: { state: "s", code: "c", error: null } });
});

it.each([true, false])(
  "completes once without a login session in StrictMode (ok=%s)",
  async (ok) => {
    useAuthStore.getState().clearSession();
    // Started on this site: finish here.
    const lookup = vi.spyOn(integrationService, "oauthReturnTo").mockResolvedValue({
      data: { return_to: null },
    } as Awaited<ReturnType<typeof integrationService.oauthReturnTo>>);
    const complete = vi.spyOn(integrationService, "completeOAuth").mockResolvedValue({
      data: { ok, connection_id: "connection", message: "Done" },
    } as Awaited<ReturnType<typeof integrationService.completeOAuth>>);
    const close = vi.spyOn(window, "close").mockImplementation(() => {});
    vi.useFakeTimers();
    render(
      <StrictMode>
        <OAuthReturn
          callback={callback(`state-${ok}`, ok ? "code=google-code" : "error=access_denied")}
        />
      </StrictMode>,
    );
    await act(async () => {
      for (let i = 0; i < 5; i += 1) await Promise.resolve();
    });
    expect(screen.getByText(ok ? "Sign-in completed" : /We couldn't finish/)).toBeInTheDocument();
    expect(lookup).toHaveBeenCalledTimes(1);
    expect(complete).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().status).toBe("anonymous");
    act(() => vi.advanceTimersByTime(1500));
    expect(close).toHaveBeenCalledTimes(ok ? 1 : 0);
  },
);

it("forwards a sign-in started on another site to that site's connect dialog", () => {
  const instagram = readOAuthReturn({
    pathname: "/dashboard/setup/creator/accounts/connect/instagram",
    search: "?state=s1&code=meta-code#_",
  })!;
  const published = "https://brandbridge-ai.com";
  const local = "http://localhost:5173/dashboard/setup/creator/accounts/connect/instagram";

  expect(forwardUrl(instagram, local, published)).toBe(`${local}?state=s1&code=meta-code%23_`);
  // Started here, unknown, or not our connect dialog for this platform: finish here.
  expect(
    forwardUrl(
      instagram,
      `${published}/dashboard/setup/creator/accounts/connect/instagram`,
      published,
    ),
  ).toBeNull();
  expect(forwardUrl(instagram, null, published)).toBeNull();
  expect(forwardUrl(instagram, "http://localhost:5173/somewhere", published)).toBeNull();
  expect(
    forwardUrl(
      instagram,
      "http://localhost:5173/dashboard/setup/creator/accounts/connect/youtube",
      published,
    ),
  ).toBeNull();
  // A brand sign-in started locally comes back through the same published page.
  const localBrand = "http://localhost:5173/dashboard/setup/brand/accounts/connect/instagram";
  expect(forwardUrl(instagram, localBrand, published)).toBe(
    `${localBrand}?state=s1&code=meta-code%23_`,
  );
  expect(forwardUrl(instagram, "javascript:alert(1)", published)).toBeNull();
  expect(forwardUrl(instagram, "not a url", published)).toBeNull();

  const denied = readOAuthReturn({
    pathname: "/dashboard/setup/creator/accounts/connect/instagram",
    search: "?state=s2&error=access_denied",
  })!;
  expect(forwardUrl(denied, local, published)).toBe(`${local}?state=s2&error=access_denied`);
});
