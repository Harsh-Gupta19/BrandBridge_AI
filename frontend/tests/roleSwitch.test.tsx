import { render, screen, waitFor, within } from "@testing-library/react";
import type React from "react";
import userEvent from "@testing-library/user-event";
import { AxiosHeaders, type AxiosResponse, type InternalAxiosRequestConfig } from "axios";
import { createMemoryRouter, MemoryRouter, Route, RouterProvider, Routes } from "react-router-dom";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { paths } from "@/app/paths";
import { queryClient } from "@/app/queryClient";
import { RoleSwitcher } from "@/components/RoleSwitcher/RoleSwitcher";
import { profileLine } from "@/components/RoleSwitcher/profileLine";
import { useAuthStore } from "@/features/auth/authStore";
import { RequireActiveRole } from "@/features/auth/RouteGuards";
import { startSession, switchActiveRole } from "@/features/auth/session";
import { DashboardLayout } from "@/pages/dashboard/DashboardLayout";
import { BrandSetupCard } from "@/pages/dashboard/home/BrandSetupCard";
import { CreatorSetupCard } from "@/pages/dashboard/home/CreatorSetupCard";
import { api } from "@/services/apiClient";
import { authService } from "@/services/Auth/authService";
import type { MeResponse, RoleProfileSummary, UserRole } from "@/services/Auth/types";

const tokens = { access_token: "t", token_type: "bearer" as const, expires_in: 1800 };

const creatorProfile: RoleProfileSummary = {
  role: "CREATOR",
  profile_id: null,
  display_name: null,
  initials: "A",
  status: null,
  completeness: 0,
  publish_threshold: 0.6,
  setup_step: null,
};
const brandProfile: RoleProfileSummary = {
  role: "BRAND",
  profile_id: "b-1",
  display_name: "Aurum Foods",
  initials: "AF",
  status: "DRAFT",
  completeness: 0.45,
  publish_threshold: 0.6,
  setup_step: "PRODUCTS",
};

function me(activeRole: UserRole | null, roles: UserRole[] = ["BRAND", "CREATOR"]): MeResponse {
  return {
    id: "u-1",
    email: "aarav@aurumfoods.in",
    roles,
    is_active: true,
    active_role: activeRole,
    profiles: [creatorProfile, brandProfile].filter((p) => roles.includes(p.role)),
  };
}

function ok<T>(data: T) {
  return { data, status: 200 } as AxiosResponse<T>;
}

function signInDual(activeRole: UserRole = "BRAND") {
  useAuthStore.getState().signIn({ user: me(null), tokens });
  useAuthStore.getState().confirmUser(me(activeRole));
}

beforeEach(() => {
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
  queryClient.clear();
});

afterEach(() => {
  useAuthStore.getState().clearSession();
});

// ---- Store ------------------------------------------------------------------------------

describe("authStore", () => {
  it("signs in with CREATOR first until /auth/me answers, then takes the server's role", () => {
    useAuthStore.getState().signIn({ user: me(null), tokens });
    expect(useAuthStore.getState().activeRole).toBe("CREATOR");
    expect(useAuthStore.getState().profiles).toEqual([]);
    useAuthStore.getState().confirmUser(me("BRAND"));
    expect(useAuthStore.getState()).toMatchObject({
      activeRole: "BRAND",
      profiles: [creatorProfile, brandProfile],
      user: { id: "u-1", email: "aarav@aurumfoods.in", roles: ["BRAND", "CREATOR"], is_active: true },
    });
    // The user object holds only the user, not the profiles.
    expect(useAuthStore.getState().user).not.toHaveProperty("profiles");
  });

  it("keeps the role valid: a role the user doesn't hold falls back to the default", () => {
    useAuthStore.getState().signIn({ user: me(null, ["BRAND"]), tokens });
    expect(useAuthStore.getState().activeRole).toBe("BRAND");
    useAuthStore.getState().confirmUser(me("CREATOR", ["BRAND"]));
    expect(useAuthStore.getState().activeRole).toBe("BRAND");
    useAuthStore.getState().confirmUser(me(null, ["BRAND", "CREATOR"]));
    expect(useAuthStore.getState().activeRole).toBe("CREATOR");
  });

  it("a plain user (no active_role) keeps the current role and profiles", () => {
    signInDual("BRAND");
    const full = me("BRAND");
    useAuthStore.getState().confirmUser({
      id: full.id,
      email: full.email,
      roles: full.roles,
      is_active: full.is_active,
    });
    expect(useAuthStore.getState().activeRole).toBe("BRAND");
    expect(useAuthStore.getState().profiles).toHaveLength(2);
  });

  it("startSession reads the stored role after login", async () => {
    const getMe = vi.spyOn(authService, "me").mockResolvedValue(ok(me("BRAND")));
    await startSession({ user: me(null), tokens });
    expect(getMe).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().activeRole).toBe("BRAND");
  });

  it("startSession is not signed in until /auth/me has answered (no default-role moment)", async () => {
    let resolve!: (value: AxiosResponse<MeResponse>) => void;
    vi.spyOn(authService, "me").mockReturnValue(new Promise((done) => (resolve = done)));
    const pending = startSession({ user: me(null), tokens });
    // The token is there for the call, but the session isn't signed in yet.
    expect(useAuthStore.getState()).toMatchObject({ status: "anonymous", accessToken: "t", activeRole: null });
    resolve(ok(me("BRAND")));
    await pending;
    expect(useAuthStore.getState()).toMatchObject({ status: "authenticated", activeRole: "BRAND" });
  });

  it("startSession stays signed in with the default when /auth/me fails", async () => {
    vi.spyOn(authService, "me").mockRejectedValue(new Error("offline"));
    await startSession({ user: me(null), tokens });
    expect(useAuthStore.getState()).toMatchObject({ status: "authenticated", activeRole: "CREATOR" });
  });
});

// ---- Switch -----------------------------------------------------------------------------

describe("switchActiveRole", () => {
  it("is optimistic, drops the old role's queries (not auth's) and stores the role", async () => {
    signInDual("BRAND");
    queryClient.setQueryData(["auth", "me"], 1);
    queryClient.setQueryData(["campaigns"], 2);
    let resolve!: (value: AxiosResponse<MeResponse>) => void;
    const put = vi
      .spyOn(authService, "setActiveRole")
      .mockReturnValue(new Promise((done) => (resolve = done)));

    const pending = switchActiveRole("CREATOR");
    expect(useAuthStore.getState().activeRole).toBe("CREATOR"); // before the server answers
    expect(queryClient.getQueryData(["campaigns"])).toBeUndefined();
    expect(queryClient.getQueryData(["auth", "me"])).toBe(1);
    resolve(ok(me("CREATOR")));
    await expect(pending).resolves.toBe(true);
    expect(put).toHaveBeenCalledWith("CREATOR");
    expect(useAuthStore.getState().activeRole).toBe("CREATOR");
  });

  it("rolls back with a toast when the server refuses", async () => {
    signInDual("BRAND");
    vi.spyOn(authService, "setActiveRole").mockRejectedValue(new Error("403"));
    const error = vi.spyOn(toast, "error").mockReturnValue(1);
    await expect(switchActiveRole("CREATOR")).resolves.toBe(false);
    expect(useAuthStore.getState().activeRole).toBe("BRAND");
    expect(error).toHaveBeenCalledWith("Couldn't switch role. Please try again.");
  });

  it("does nothing when the role is already active", async () => {
    signInDual("BRAND");
    const put = vi.spyOn(authService, "setActiveRole");
    await expect(switchActiveRole("BRAND")).resolves.toBe(true);
    expect(put).not.toHaveBeenCalled();
  });
});

// ---- Header on every request ---------------------------------------------------------------

describe("X-Active-Role", () => {
  async function headersOf(url: string) {
    let seen: InternalAxiosRequestConfig | undefined;
    await api.get(url, {
      adapter: async (config) => {
        seen = config;
        return { status: 200, data: {}, headers: new AxiosHeaders(), config, statusText: "OK" };
      },
    });
    return seen!.headers;
  }

  it("goes out on every API call with the active role", async () => {
    signInDual("BRAND");
    for (const url of ["/search", "/campaigns", "/knowledge/ask", "/creators/me"]) {
      expect((await headersOf(url))["X-Active-Role"]).toBe("BRAND");
    }
    useAuthStore.getState().setActiveRole("CREATOR");
    expect((await headersOf("/search"))["X-Active-Role"]).toBe("CREATOR");
  });

  it("is not sent without a session", async () => {
    expect((await headersOf("/health"))["X-Active-Role"]).toBeUndefined();
  });
});

// ---- RoleSwitcher ---------------------------------------------------------------------------

function renderSwitcher() {
  const router = createMemoryRouter(
    [
      { path: "/somewhere", element: <RoleSwitcher /> },
      { path: paths.dashboard.home, element: <p>home page</p> },
    ],
    { initialEntries: ["/somewhere"] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

describe("RoleSwitcher", () => {
  it("shows the v9 menu: one row per profile, the active one checked, two inactive items", async () => {
    signInDual("BRAND");
    renderSwitcher();
    const trigger = screen.getByRole("button", { name: "Account and role, Brand" });
    expect(trigger).toHaveTextContent("Brand · Aurum Foods");
    await userEvent.click(trigger);
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText("Switch role")).toBeInTheDocument();
    const items = within(menu).getAllByRole("menuitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "AYour creator profileCREATOR · not started",
      "AFAurum FoodsBRAND · in progress · 45% set up",
      "Account settings",
      "Add another roleboth held",
      "Sign out",
    ]);
    expect(within(items[1]).getByLabelText("Active role")).toBeInTheDocument();
    expect(within(items[0]).queryByLabelText("Active role")).not.toBeInTheDocument();
    expect(items[2]).toHaveAttribute("aria-disabled", "true");
    expect(items[3]).toHaveAttribute("aria-disabled", "true");
    expect(items[4]).not.toHaveAttribute("aria-disabled");
  });

  it("a one-role user gets the menu with one profile and no 'both held'", async () => {
    useAuthStore.getState().signIn({ user: me(null, ["CREATOR"]), tokens });
    useAuthStore.getState().confirmUser(me("CREATOR", ["CREATOR"]));
    renderSwitcher();
    await userEvent.click(screen.getByRole("button", { name: "Account and role, Creator" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getAllByText(/CREATOR ·|BRAND ·/)).toHaveLength(1);
    expect(within(menu).queryByText("both held")).not.toBeInTheDocument();
  });

  it("picking the other profile switches and opens that role's home", async () => {
    signInDual("BRAND");
    const put = vi.spyOn(authService, "setActiveRole").mockResolvedValue(ok(me("CREATOR")));
    const router = renderSwitcher();
    await userEvent.click(screen.getByRole("button", { name: "Account and role, Brand" }));
    await userEvent.click(await screen.findByText("Your creator profile"));
    expect(put).toHaveBeenCalledWith("CREATOR");
    expect(useAuthStore.getState().activeRole).toBe("CREATOR");
    await waitFor(() => expect(router.state.location.pathname).toBe(paths.dashboard.home));
  });

  it("the inactive items do nothing", async () => {
    signInDual("BRAND");
    const put = vi.spyOn(authService, "setActiveRole");
    const router = renderSwitcher();
    await userEvent.click(screen.getByRole("button", { name: "Account and role, Brand" }));
    await userEvent.click(await screen.findByText("Account settings"));
    await userEvent.click(screen.getByText("Add another role"));
    expect(put).not.toHaveBeenCalled();
    expect(router.state.location.pathname).toBe("/somewhere");
  });

  it("formats each profile line", () => {
    expect(profileLine({ ...brandProfile, status: "PUBLISHED", completeness: 1 })).toBe(
      "BRAND · published · 100% set up",
    );
    expect(profileLine({ ...brandProfile, status: "NOT_STARTED" })).toBe("BRAND · not started");
    expect(profileLine(creatorProfile)).toBe("CREATOR · not started");
    // A draft at 0 % reads like the Home card: not started.
    expect(profileLine({ ...brandProfile, status: "DRAFT", completeness: 0 })).toBe("BRAND · not started");
  });
});

// ---- RequireActiveRole -----------------------------------------------------------------------

function renderGuarded(role: "CREATOR" | "BRAND", at = "/guarded/page?tab=2") {
  return render(
    <MemoryRouter initialEntries={[at]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route element={<RequireActiveRole role={role} />}>
          <Route path="/guarded/page" element={<p>the guarded page</p>} />
        </Route>
        <Route path={paths.dashboard.home} element={<p>home page</p>} />
        <Route path={paths.login} element={<p>login page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("RequireActiveRole", () => {
  it("opens the page in the active role", () => {
    signInDual("CREATOR");
    renderGuarded("CREATOR");
    expect(screen.getByText("the guarded page")).toBeInTheDocument();
  });

  it("offers a switch when the role is held but not active, and stays on the URL", async () => {
    signInDual("CREATOR");
    const put = vi.spyOn(authService, "setActiveRole").mockResolvedValue(ok(me("BRAND")));
    renderGuarded("BRAND");
    expect(
      screen.getByRole("heading", { name: "This page belongs to your brand profile" }),
    ).toBeInTheDocument();
    expect(screen.getByText("You're working as a creator right now. Switch to open this page."))
      .toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch to Brand" }));
    expect(put).toHaveBeenCalledWith("BRAND");
    expect(await screen.findByText("the guarded page")).toBeInTheDocument();
  });

  it("sends a user who doesn't hold the role home", () => {
    useAuthStore.getState().signIn({ user: me(null, ["CREATOR"]), tokens });
    renderGuarded("BRAND");
    expect(screen.getByText("home page")).toBeInTheDocument();
  });

  it("sends an anonymous visitor to login", () => {
    renderGuarded("BRAND");
    expect(screen.getByText("login page")).toBeInTheDocument();
  });
});

// ---- Nav per role ------------------------------------------------------------------------------

function renderLayout() {
  const router = createMemoryRouter(
    [{ path: "/dashboard", element: <DashboardLayout />, children: [{ path: "home", element: <p /> }] }],
    { initialEntries: ["/dashboard/home"] },
  );
  render(<RouterProvider router={router} />);
}

function navLabels() {
  return within(screen.getByRole("navigation", { name: "Primary navigation" }))
    .getAllByRole("link")
    .map((link) => link.textContent);
}

describe("nav per active role", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_RAG_ENABLED", "true");
    vi.stubEnv("VITE_MATCHING_V2_ENABLED", "true");
  });
  afterEach(() => vi.unstubAllEnvs());

  it("creator: Home · Opportunities · Proposals · Collaborations · Knowledge · Wall · My profile", () => {
    signInDual("CREATOR");
    renderLayout();
    expect(navLabels()).toEqual([
      "Home", "Opportunities", "Proposals", "Collaborations", "Knowledge", "Wall", "My profile",
    ]);
  });

  it("brand: Home · Campaigns · Discover · Proposals · Collaborations · Knowledge · Wall · Brand profile", () => {
    signInDual("BRAND");
    renderLayout();
    expect(navLabels()).toEqual([
      "Home",
      "Campaigns",
      "Discover",
      "Proposals",
      "Collaborations",
      "Knowledge",
      "Wall",
      "Brand profile",
    ]);
  });
});

// ---- A03: the Home setup cards switch first ---------------------------------------------------

describe("A03 setup cards switch the role before opening setup", () => {
  function renderCard(card: React.ReactNode) {
    const router = createMemoryRouter(
      [
        { path: "/dashboard/home", element: card },
        { path: "*", element: <p>setup page</p> },
      ],
      { initialEntries: ["/dashboard/home"] },
    );
    render(<RouterProvider router={router} />);
    return router;
  }

  it("Start creator setup, from Brand mode", async () => {
    signInDual("BRAND");
    const put = vi.spyOn(authService, "setActiveRole").mockResolvedValue(ok(me("CREATOR")));
    const router = renderCard(<CreatorSetupCard profile={null} email="aarav@aurumfoods.in" />);
    await userEvent.click(screen.getByRole("button", { name: /Start creator setup/ }));
    expect(put).toHaveBeenCalledWith("CREATOR");
    expect(useAuthStore.getState().activeRole).toBe("CREATOR");
    await waitFor(() =>
      expect(router.state.location.pathname).toMatch(/^\/dashboard\/setup\/creator\//),
    );
    expect(screen.queryByText(/This page belongs to your/)).not.toBeInTheDocument();
  });

  it("Start brand setup, from Creator mode", async () => {
    signInDual("CREATOR");
    const put = vi.spyOn(authService, "setActiveRole").mockResolvedValue(ok(me("BRAND")));
    const router = renderCard(<BrandSetupCard profile={null} />);
    await userEvent.click(screen.getByRole("button", { name: /Start brand setup/ }));
    expect(put).toHaveBeenCalledWith("BRAND");
    expect(useAuthStore.getState().activeRole).toBe("BRAND");
    await waitFor(() =>
      expect(router.state.location.pathname).toMatch(/^\/dashboard\/setup\/brand\//),
    );
  });
});
