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
  tokens: { access_token: "t", refresh_token: "r", token_type: "bearer", expires_in: 1800 },
  user: { id: "1", email: "priya@example.com", roles: ["CREATOR"], is_active: true },
};

function renderAt(path: string) {
  return render(
    <MemoryRouter
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      initialEntries={[path]}
    >
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/dashboard/creator-portal" element={<p>Dashboard home</p>} />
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
    await waitFor(() => expect(screen.getByLabelText("Email")).toHaveFocus());
  });

  it("signs in and goes to the dashboard", async () => {
    const login = vi
      .spyOn(authService, "login")
      .mockResolvedValue({ data: session, status: 200 } as AxiosResponse<AuthResponse>);
    renderAt("/login");

    await userEvent.type(screen.getByLabelText("Email"), "priya@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "secret123");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Dashboard home")).toBeInTheDocument();
    expect(login).toHaveBeenCalledWith(expect.any(AbortSignal), {
      email: "priya@example.com",
      password: "secret123",
    });
    expect(useAuthStore.getState().accessToken).toBe("t");
  });
});

describe("RegisterPage", () => {
  it("shows every validation error from the mockup", async () => {
    renderAt("/register");
    await userEvent.type(screen.getByLabelText("Email"), "not-an-email");
    await userEvent.type(screen.getByLabelText("Password"), "abc");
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

    await userEvent.click(screen.getByRole("radio", { name: /I'm a creator/ }));
    await userEvent.type(screen.getByLabelText("Email"), "priya@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Abcdefg1!");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("Dashboard home")).toBeInTheDocument();
    expect(register).toHaveBeenCalledWith(expect.any(AbortSignal), {
      role: "CREATOR",
      accepted_terms: true,
      email: "priya@example.com",
      password: "Abcdefg1!",
    });
  });
});
