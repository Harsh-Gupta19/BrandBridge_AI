import { delay, http, HttpResponse } from "msw";

import { env } from "@/config/env";
import type { CreatorProfileWrite, Platform } from "@/services/Creators/types";
import type { StartConnectionRequest } from "@/services/Integrations/types";

import * as creatorMock from "./creatorMock";

// Auth is implemented by the backend; requests pass through to the real API.
// Creator profile and social connection endpoints are mocked until the backend implements them.
const url = (path: string) => `${env.apiBaseUrl}${env.apiPrefix}${path}`;

const notFound = (detail: string) => HttpResponse.json({ detail }, { status: 404 });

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
    const result = creatorMock.createProfile(userOf(request), body);
    if (result === "exists") {
      return HttpResponse.json({ detail: "creator_profile_exists" }, { status: 409 });
    }
    return HttpResponse.json(result, { status: 201 });
  }),

  http.put(url("/creators/:creatorId"), async ({ request, params }) => {
    await delay(500);
    const body = (await request.json()) as CreatorProfileWrite;
    const profile = creatorMock.updateProfile(userOf(request), String(params.creatorId), body);
    return profile ? HttpResponse.json(profile) : notFound("Creator profile not found.");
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

  http.post(url("/integrations/:platform/:accountId/sync"), async ({ request, params }) => {
    await delay(800);
    const account = creatorMock.syncAccount(userOf(request), String(params.accountId));
    return account ? HttpResponse.json(account) : notFound("Account not found.");
  }),

  http.delete(url("/integrations/:platform/:accountId"), async ({ request, params }) => {
    await delay(400);
    const removed = creatorMock.disconnectAccount(userOf(request), String(params.accountId));
    return removed ? new HttpResponse(null, { status: 204 }) : notFound("Account not found.");
  }),
];
