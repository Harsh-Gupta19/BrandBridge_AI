import { delay, http, HttpResponse } from "msw";

import { env } from "@/config/env";
import type { CreatorProfileWrite, Platform } from "@/services/Creators/types";
import type { StartConnectionRequest } from "@/services/Integrations/types";

import * as creatorMock from "./creatorMock";

// Auth always goes to the real API. With VITE_API_MOCKS=true the creator profile and social
// connection endpoints are answered here instead (offline work, demos, tests); the real
// endpoints live in backend/app/api/v1/endpoints/creators.py and integrations.py.
const url = (path: string) => `${env.apiBaseUrl}${env.apiPrefix}${path}`;

const notFound = (detail: string) => HttpResponse.json({ detail }, { status: 404 });

const conflict = (error: unknown) => {
  if (error instanceof creatorMock.MockConflict) {
    return HttpResponse.json({ detail: error.message }, { status: 409 });
  }
  throw error;
};

const platformParam = (value: string | readonly string[] | undefined) =>
  String(value).toUpperCase() as Platform;

const userOf = (request: Request) => creatorMock.userKey(request.headers.get("Authorization"));

export const handlers = [
  http.get(url("/creators/me"), async ({ request }) => {
    await delay(300);
    const profile = creatorMock.getProfile(userOf(request));
    return profile ? HttpResponse.json(profile) : notFound("Creator profile not found.");
  }),

  http.post(url("/creators"), async ({ request }) => {
    await delay(500);
    const body = (await request.json()) as CreatorProfileWrite;
    try {
      const { profile, created } = creatorMock.createProfile(userOf(request), body);
      return HttpResponse.json(profile, { status: created ? 201 : 200 });
    } catch (error) {
      return conflict(error);
    }
  }),

  http.put(url("/creators/:creatorId"), async ({ request, params }) => {
    await delay(500);
    const body = (await request.json()) as CreatorProfileWrite;
    try {
      const profile = creatorMock.updateProfile(userOf(request), String(params.creatorId), body);
      return profile ? HttpResponse.json(profile) : notFound("Creator profile not found.");
    } catch (error) {
      return conflict(error);
    }
  }),

  http.get(url("/creators/:creatorId/content"), async ({ request, params }) => {
    await delay(200);
    const query = new URL(request.url).searchParams;
    const page = creatorMock.listContent(userOf(request), String(params.creatorId), {
      platform: (query.get("platform") as Platform | null) ?? undefined,
      limit: Number(query.get("limit") ?? 20),
      offset: Number(query.get("offset") ?? 0),
    });
    return page ? HttpResponse.json(page) : notFound("Creator profile not found.");
  }),

  http.post(url("/integrations/:platform/connections"), async ({ request, params }) => {
    await delay(300);
    const body = (await request.json()) as StartConnectionRequest;
    return HttpResponse.json(creatorMock.startConnection(platformParam(params.platform), body), {
      status: 201,
    });
  }),

  http.get(url("/integrations/connections/:connectionId"), async ({ params }) => {
    await delay(150);
    const connection = creatorMock.getConnection(String(params.connectionId));
    return connection ? HttpResponse.json(connection) : notFound("Connection not found.");
  }),

  http.post(url("/integrations/connections/:connectionId/cancel"), async ({ params }) => {
    await delay(150);
    const connection = creatorMock.cancelConnection(String(params.connectionId));
    return connection ? HttpResponse.json(connection) : notFound("Connection not found.");
  }),

  http.delete(url("/integrations/:platform/:accountId"), async ({ request, params }) => {
    await delay(400);
    const removed = creatorMock.disconnectAccount(userOf(request), String(params.accountId));
    return removed ? new HttpResponse(null, { status: 204 }) : notFound("Account not found.");
  }),
];
