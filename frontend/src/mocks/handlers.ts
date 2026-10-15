import { bypass, delay, http, HttpResponse, passthrough } from "msw";

import { env } from "@/config/env";
import type { AddByHandleRequest, BrandProfileWrite } from "@/services/Brands/types";
import type { CampaignWrite } from "@/services/Campaigns/types";
import type { CreatorProfileWrite } from "@/services/Creators/types";
import type { StartConnectionRequest } from "@/services/Integrations/types";
import type { Platform } from "@/services/Social/types";

import * as brandMock from "./brandMock";
import { seedBrandProfile } from "./brandSeeds";
import * as campaignMock from "./campaignMock";
import * as connectionMock from "./connectionMock";
import * as creatorMock from "./creatorMock";

// Auth always goes to the real API. With VITE_API_MOCKS=true the creator, brand, campaign and
// social connection endpoints are answered here instead (offline work, demos, tests). The real
// creator endpoints live in backend/app/api/v1/endpoints/creators.py and integrations.py; the
// brand and campaign ones follow the same contract (services/Brands, services/Campaigns).
const url = (path: string) => `${env.apiBaseUrl}${env.apiPrefix}${path}`;

const notFound = (detail: string) => HttpResponse.json({ detail }, { status: 404 });

const conflict = (error: unknown) => {
  if (error instanceof connectionMock.MockConflict) {
    return HttpResponse.json({ detail: error.message }, { status: 409 });
  }
  throw error;
};

const platformParam = (value: string | readonly string[] | undefined) =>
  String(value).toUpperCase() as Platform;

const userOf = (request: Request) => creatorMock.userKey(request.headers.get("Authorization"));
const emailOf = (request: Request) => creatorMock.userEmail(request.headers.get("Authorization"));

/**
 * VITE_API_MOCKS=brands: connections are read by the real backend. Before a brand save, fetch
 * each connection the mock doesn't know from the backend so it can be saved from real data.
 */
async function loadRealConnections(request: Request, body: BrandProfileWrite) {
  for (const { connection_id } of body.social_accounts ?? []) {
    if (connectionMock.isKnownConnection(connection_id)) continue;
    const response = await fetch(
      bypass(
        new Request(url(`/integrations/connections/${connection_id}`), {
          headers: { Authorization: request.headers.get("Authorization") ?? "" },
        }),
      ),
    );
    if (response.ok) connectionMock.registerExternalConnection(await response.json());
  }
}

const creatorHandlers = [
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
];

const brandHandlers = [
  http.get(url("/brands/me"), async ({ request }) => {
    await delay(300);
    seedBrandProfile(userOf(request), emailOf(request));
    const profile = brandMock.getProfile(userOf(request));
    return profile ? HttpResponse.json(profile) : notFound("Brand profile not found.");
  }),

  http.get(url("/brands/me/setup/found"), async ({ request }) => {
    await delay(400);
    const found = brandMock.getFound(userOf(request));
    return found ? HttpResponse.json(found) : notFound("Brand profile not found.");
  }),

  http.get(url("/brands/me/dashboard"), async ({ request }) => {
    await delay(300);
    seedBrandProfile(userOf(request), emailOf(request));
    const dashboard = campaignMock.dashboardFor(userOf(request));
    return dashboard ? HttpResponse.json(dashboard) : notFound("Brand profile not found.");
  }),

  http.post(url("/brands"), async ({ request }) => {
    await delay(500);
    const body = (await request.json()) as BrandProfileWrite;
    await loadRealConnections(request, body);
    try {
      const { profile, created } = brandMock.createProfile(userOf(request), body);
      return HttpResponse.json(profile, { status: created ? 201 : 200 });
    } catch (error) {
      return conflict(error);
    }
  }),

  http.put(url("/brands/:brandId"), async ({ request, params }) => {
    await delay(500);
    const body = (await request.json()) as BrandProfileWrite;
    await loadRealConnections(request, body);
    try {
      const profile = brandMock.updateProfile(userOf(request), String(params.brandId), body);
      return profile ? HttpResponse.json(profile) : notFound("Brand profile not found.");
    } catch (error) {
      return conflict(error);
    }
  }),

  http.post(url("/brands/:brandId/social-accounts"), async ({ request, params }) => {
    await delay(1200);
    const body = (await request.json()) as AddByHandleRequest;
    const profile = brandMock.addByHandle(userOf(request), String(params.brandId), body);
    return profile ? HttpResponse.json(profile, { status: 201 }) : notFound("Brand not found.");
  }),

  http.post(url("/brands/:brandId/documents"), async ({ request, params }) => {
    await delay(800);
    const form = await request.formData();
    const file = form.get("file");
    if (!(file instanceof File)) {
      return HttpResponse.json({ detail: "Choose a PDF to upload." }, { status: 422 });
    }
    try {
      const document = brandMock.addDocument(userOf(request), String(params.brandId), file);
      return document
        ? HttpResponse.json(document, { status: 201 })
        : notFound("Brand profile not found.");
    } catch (error) {
      return conflict(error);
    }
  }),
];

// A brand account lives in the mock; anything else goes on to the next handler or the backend.
const brandDisconnect = http.delete(
  url("/integrations/:platform/:accountId"),
  async ({ request, params }) => {
    if (!brandMock.disconnectAccount(userOf(request), String(params.accountId)))
      return passthrough();
    await delay(300);
    return new HttpResponse(null, { status: 204 });
  },
);

const campaignHandlers = [
  http.get(url("/campaigns"), async ({ request }) => {
    await delay(300);
    seedBrandProfile(userOf(request), emailOf(request));
    return HttpResponse.json(campaignMock.listCampaigns(userOf(request)));
  }),

  http.get(url("/competitors"), async ({ request }) => {
    await delay(150);
    const query = new URL(request.url).searchParams.get("q") ?? "";
    return HttpResponse.json(campaignMock.searchCompetitors(query));
  }),

  http.get(url("/campaigns/:campaignId"), async ({ request, params }) => {
    await delay(250);
    const campaign = campaignMock.getCampaign(userOf(request), String(params.campaignId));
    return campaign ? HttpResponse.json(campaign) : notFound("Campaign not found.");
  }),

  http.post(url("/campaigns"), async ({ request }) => {
    const body = (await request.json()) as CampaignWrite;
    // Reading the brief takes a few seconds on the server.
    await delay(body.read_brief ? 2500 : 500);
    try {
      return HttpResponse.json(campaignMock.createCampaign(userOf(request), body), {
        status: 201,
      });
    } catch (error) {
      return conflict(error);
    }
  }),

  http.put(url("/campaigns/:campaignId"), async ({ request, params }) => {
    const body = (await request.json()) as CampaignWrite;
    await delay(body.read_brief ? 2500 : 500);
    try {
      const campaign = campaignMock.updateCampaign(
        userOf(request),
        String(params.campaignId),
        body,
      );
      return campaign ? HttpResponse.json(campaign) : notFound("Campaign not found.");
    } catch (error) {
      return conflict(error);
    }
  }),
];

const integrationHandlers = [
  http.post(url("/integrations/:platform/connections"), async ({ request, params }) => {
    await delay(300);
    const body = (await request.json()) as StartConnectionRequest;
    return HttpResponse.json(connectionMock.startConnection(platformParam(params.platform), body), {
      status: 201,
    });
  }),

  http.get(url("/integrations/connections/:connectionId"), async ({ params }) => {
    await delay(150);
    const connection = connectionMock.getConnection(String(params.connectionId));
    return connection ? HttpResponse.json(connection) : notFound("Connection not found.");
  }),

  http.post(url("/integrations/connections/:connectionId/cancel"), async ({ params }) => {
    await delay(150);
    const connection = connectionMock.cancelConnection(String(params.connectionId));
    return connection ? HttpResponse.json(connection) : notFound("Connection not found.");
  }),

  http.delete(url("/integrations/:platform/:accountId"), async ({ request, params }) => {
    await delay(400);
    const user = userOf(request);
    const accountId = String(params.accountId);
    const removed =
      brandMock.disconnectAccount(user, accountId) ||
      creatorMock.disconnectAccount(user, accountId);
    return removed ? new HttpResponse(null, { status: 204 }) : notFound("Account not found.");
  }),
];

// "brands" mode mocks only what has no backend yet; creator and social calls stay real.
export const handlers = env.mockSocial
  ? [...creatorHandlers, ...brandHandlers, ...campaignHandlers, ...integrationHandlers]
  : [...brandHandlers, brandDisconnect, ...campaignHandlers];
