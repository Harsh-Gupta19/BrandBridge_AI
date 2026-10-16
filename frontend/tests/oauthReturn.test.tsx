import { StrictMode } from "react";
import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { OAuthReturn } from "@/features/creators/setup/OAuthReturn";
import { readOAuthReturn } from "@/features/creators/setup/readOAuthReturn";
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

it.each([true, false])(
  "completes once without a login session in StrictMode (ok=%s)",
  async (ok) => {
    useAuthStore.getState().clearSession();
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
      await Promise.resolve();
    });
    expect(screen.getByText(ok ? "Sign-in completed" : /We couldn't finish/)).toBeInTheDocument();
    expect(complete).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().status).toBe("anonymous");
    act(() => vi.advanceTimersByTime(1500));
    expect(close).toHaveBeenCalledTimes(ok ? 1 : 0);
  },
);
