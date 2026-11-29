import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/features/auth/authStore";
import { LoginPage } from "@/pages/login/LoginPage";
import { RegisterPage } from "@/pages/register/RegisterPage";
import { authService } from "@/services/Auth/authService";
import type { AuthResponse } from "@/services/Auth/types";

const session: AuthResponse = {
  tokens: { access_token: "t", token_type: "bearer", expires_in: 1800 },
  user: { id: "1", email: "priya@example.com", roles: ["CREATOR"], is_active: true },
};

function renderAt(path: string | { pathname: string; state: unknown }) {
  return render(
    <MemoryRouter
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      initialEntries={[path]}
    >
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/dashboard/home" element={<p>Dashboard home</p>} />
        <Route path="/dashboard/campaigns/:id" element={<p>Last user's campaign</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  useAuthStore.getState().clearSession();
});

describe("LoginPage", () => {
  it("shows validation errors on an empty submit", async () => {
    renderAt("/login");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Enter your email address")).toBeInTheDocument();
    expect(screen.getByText("Enter your password")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText(/^Email/)).toHaveFocus());
  });

  it("signs in and goes to the dashboard", async () => {
    const login = vi
      .spyOn(authService, "login")
      .mockResolvedValue({ data: session, status: 200 } as AxiosResponse<AuthResponse>);
    renderAt("/login");

    await userEvent.type(screen.getByLabelText(/^Email/), "priya@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "secret123");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Dashboard home")).toBeInTheDocument();
    expect(login).toHaveBeenCalledWith(expect.any(AbortSignal), {
      email: "priya@example.com",
      password: "secret123",
      remember: true,
    });
    expect(useAuthStore.getState().accessToken).toBe("t");
    expect(localStorage.length).toBe(0);
  });
});

describe("LoginPage after someone else signed out", () => {
  it("goes home, not to the page the previous user was on", async () => {
    vi.spyOn(authService, "login").mockResolvedValue({
      data: session,
      status: 200,
    } as AxiosResponse<AuthResponse>);
    // A brand signed out on a campaign page; the guard used to remember it as "from".
    renderAt({ pathname: "/login", state: { from: { pathname: "/dashboard/campaigns/c1" } } });

    await userEvent.type(screen.getByLabelText(/^Email/), "priya@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "secret123");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Dashboard home")).toBeInTheDocument();
    expect(screen.queryByText("Last user's campaign")).not.toBeInTheDocument();
  });
});

describe("RegisterPage", () => {
  it("shows every validation error from the mockup", async () => {
    renderAt("/register");
    await userEvent.type(screen.getByLabelText(/^Email/), "not-an-email");
    await userEvent.type(screen.getByLabelText(/^Password/), "abc");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("Choose how you will use BrandBridge")).toBeInTheDocument();
    expect(screen.getByText("That does not look like an email address")).toBeInTheDocument();
    expect(screen.getByText("Use at least 8 characters")).toBeInTheDocument();
    expect(screen.getByText("You need to accept the terms to continue")).toBeInTheDocument();
    expect(screen.getByText("Too short")).toBeInTheDocument();
  });

  it("registers with the chosen role", async () => {
    const register = vi
      .spyOn(authService, "register")
      .mockResolvedValue({ data: session, status: 201 } as AxiosResponse<AuthResponse>);
    renderAt("/register");

    await userEvent.click(screen.getByRole("checkbox", { name: /I'm a creator/ }));
    await userEvent.type(screen.getByLabelText(/^Creator display name/), "Priya");
    await userEvent.type(screen.getByLabelText(/^Email/), "priya@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "Abcdefg1!");
    await userEvent.click(screen.getByRole("checkbox", { name: /I accept/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("Dashboard home")).toBeInTheDocument();
    expect(register).toHaveBeenCalledWith(expect.any(AbortSignal), {
      roles: ["CREATOR"],
      creator_profile: { display_name: "Priya", bio: "", location: "" },
      accepted_terms: true,
      email: "priya@example.com",
      password: "Abcdefg1!",
    });
  });
});

describe("Multi-profile registration", () => {
  it("requires details for both roles and submits both profiles", async () => {
    const both = {
      ...session,
      user: { ...session.user, roles: ["CREATOR", "BRAND"] as AuthResponse["user"]["roles"] },
    };
    const register = vi
      .spyOn(authService, "register")
      .mockResolvedValue({ data: both, status: 201 } as AxiosResponse<AuthResponse>);
    renderAt("/register");
    await userEvent.click(screen.getByRole("checkbox", { name: /I'm a creator/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /I'm a brand/ }));
    await userEvent.type(screen.getByLabelText(/^Email/), "priya@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "Abcdefg1!");
    await userEvent.click(screen.getByRole("checkbox", { name: /I accept/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Enter your creator display name")).toBeInTheDocument();
    expect(screen.getByText("Enter your brand name")).toBeInTheDocument();
    expect(register).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByLabelText(/^Creator display name/)).toHaveFocus());
    await userEvent.type(screen.getByLabelText(/^Creator display name/), "Priya");
    await userEvent.type(screen.getByLabelText(/^Brand name/), "Priya Studio");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Dashboard home")).toBeInTheDocument();
    expect(register).toHaveBeenCalledWith(expect.any(AbortSignal), {
      email: "priya@example.com",
      password: "Abcdefg1!",
      accepted_terms: true,
      roles: ["CREATOR", "BRAND"],
      creator_profile: { display_name: "Priya", bio: "", location: "" },
      brand_profile: { brand_name: "Priya Studio", industry: "", description: "" },
    });
    expect(useAuthStore.getState().user?.roles).toEqual(["CREATOR", "BRAND"]);
  });

  it("can deselect a profile and only submits the remaining profile", async () => {
    const register = vi
      .spyOn(authService, "register")
      .mockResolvedValue({ data: session, status: 201 } as AxiosResponse<AuthResponse>);
    renderAt("/register");
    await userEvent.click(screen.getByRole("checkbox", { name: /I'm a creator/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /I'm a brand/ }));
    await userEvent.type(screen.getByLabelText(/^Brand name/), "B".repeat(256));
    await userEvent.click(screen.getByRole("checkbox", { name: /I'm a brand/ }));
    expect(screen.queryByLabelText(/^Brand name/)).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Creator display name/), "Priya");
    await userEvent.type(screen.getByLabelText(/^Email/), "priya@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "Abcdefg1!");
    await userEvent.click(screen.getByRole("checkbox", { name: /I accept/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await screen.findByText("Dashboard home");
    expect(register.mock.calls[0][1]).not.toHaveProperty("brand_profile");
    expect(register.mock.calls[0][1].roles).toEqual(["CREATOR"]);
  });
});
