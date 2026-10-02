import { HttpResponse, delay, http } from "msw";

import { env } from "@/config/env";
import type { AuthResponse, LoginRequest, RegisterRequest } from "@/types/auth";

const url = (path: string) => `${env.apiBaseUrl}${env.apiPrefix}${path}`;

// Dev-only stand-ins until the backend auth endpoints land.
// Try: password "wrong-password" on login -> 401, email "taken@example.com" on register -> 409.
export const handlers = [
  http.post(url("/auth/login"), async ({ request }) => {
    const body = (await request.json()) as LoginRequest;
    await delay(600);
    if (body.password === "wrong-password") {
      return HttpResponse.json({ detail: "Incorrect email or password." }, { status: 401 });
    }
    return HttpResponse.json<AuthResponse>({
      access_token: "mock-token",
      token_type: "bearer",
      user: { id: "u_1", email: body.email, roles: ["brand"] },
    });
  }),

  http.post(url("/auth/register"), async ({ request }) => {
    const body = (await request.json()) as RegisterRequest;
    await delay(600);
    if (body.email === "taken@example.com") {
      return HttpResponse.json(
        { detail: "An account with this email already exists." },
        { status: 409 },
      );
    }
    return HttpResponse.json<AuthResponse>(
      {
        access_token: "mock-token",
        token_type: "bearer",
        user: { id: "u_2", email: body.email, roles: [body.role] },
      },
      { status: 201 },
    );
  }),
];
