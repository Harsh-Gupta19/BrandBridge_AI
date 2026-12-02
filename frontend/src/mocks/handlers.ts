import { delay, http, HttpResponse } from "msw";

import { env } from "@/config/env";
import type { AddByHandleRequest, BrandProfileWrite } from "@/services/Brands/types";
import type { CampaignWrite } from "@/services/Campaigns/types";
import type { CreatorProfileWrite, Platform } from "@/services/Creators/types";
import { ProfileKind, type StartConnectionRequest } from "@/services/Integrations/types";

import * as brandMock from "./brandMock";
import { seedBrandProfile } from "./brandSeeds";
import * as campaignMock from "./campaignMock";
import * as connectionMock from "./connectionMock";
import * as creatorMock from "./creatorMock";
import { taxonomyMock } from "./taxonomyMock";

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

// ---- Brand setup (D01–D05) and campaigns (D06–D09) -----------------------------------------

/** The signed-in email from the access token, so the seeded review accounts are recognised. */
const emailOf = (request: Request) => {
  const token = request.headers.get("Authorization")?.replace(/^Bearer\s+/i, "");
  try {
    const payload = JSON.parse(atob(token?.split(".")[1] ?? "")) as { email?: string };
    return payload.email?.toLowerCase() ?? null;
  } catch {
    return null;
  }
};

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

// Brand connections. A handler that returns nothing hands the request on to the next one, so
// creator connections still reach the creator handlers below, unchanged.
const brandConnectionHandlers = [
  http.post(url("/integrations/:platform/connections"), async ({ request, params }) => {
    const body = (await request.clone().json()) as StartConnectionRequest;
    if (body.profile_kind !== ProfileKind.Brand) return;
    await delay(300);
    return HttpResponse.json(connectionMock.startConnection(platformParam(params.platform), body), {
      status: 201,
    });
  }),

  http.get(url("/integrations/connections/:connectionId"), async ({ params }) => {
    if (!connectionMock.isBrandConnection(String(params.connectionId))) return;
    await delay(150);
    return HttpResponse.json(connectionMock.getConnection(String(params.connectionId)));
  }),

  http.post(url("/integrations/connections/:connectionId/cancel"), async ({ params }) => {
    if (!connectionMock.isBrandConnection(String(params.connectionId))) return;
    await delay(150);
    return HttpResponse.json(connectionMock.cancelConnection(String(params.connectionId)));
  }),

  http.delete(url("/integrations/:platform/:accountId"), async ({ request, params }) => {
    if (!brandMock.disconnectAccount(userOf(request), String(params.accountId))) return;
    await delay(400);
    return new HttpResponse(null, { status: 204 });
  }),
];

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

// The real taxonomy lives in backend/app/core/taxonomy/brandbridge_taxonomy.json (GET /taxonomy).
// The mock serves its categories and subcategories (features/taxonomy/taxonomySnapshot.ts).
const taxonomyHandlers = [
  http.get(url("/taxonomy"), async () => {
    await delay(100);
    return HttpResponse.json(taxonomyMock());
  }),
];

// GET /creators/{id}/content-analysis (shape of backend/app/schemas/content_analysis.py).
// Labels are taxonomy ids. Pick a scenario in the browser console for screenshots:
//   localStorage.setItem("mock.contentAnalysis", "ready" | "preview" | "stale" | "few")
const contentAnalysisScenario = () => {
  try {
    return window.localStorage.getItem("mock.contentAnalysis") ?? "preview";
  } catch {
    return "preview";
  }
};
const contentAnalysisHandlers = [
  http.get(url("/creators/:creatorId/content-analysis"), async ({ params }) => {
    await delay(200);
    const scenario = contentAnalysisScenario();
    const status = scenario === "preview" ? "candidate" : "active";
    const model = (output_type: string, n: number) => ({
      output_type,
      model_version_id: `00000000-0000-4000-8000-00000000000${n}`,
      model_version: `mock/${output_type.toLowerCase()}`,
      status,
    });
    const few = scenario === "few";
    return HttpResponse.json({
      creator_id: String(params.creatorId),
      status: scenario === "stale" ? "stale" : "ready",
      is_stale: scenario === "stale",
      stale_reasons: scenario === "stale" ? ["waiting_for_reprocessing"] : [],
      usable_for_matching: status === "active" && !few,
      models: [model("OUTPUT01", 1), model("COMMERCIAL_INTENT", 2), model("LANGUAGE", 3)],
      summary: {
        posts: few
          ? { total: 6, completed: 5, gated: 1, failed: 0, pending: 0 }
          : { total: 24, completed: 22, gated: 1, failed: 1, pending: 0 },
        category_shares: few
          ? { food_and_cooking: 0.6, travel: 0.4 }
          : { food_and_cooking: 0.6364, health_and_wellness: 0.2727, travel: 0.0909 },
        content_areas: few ? ["food_and_cooking"] : ["food_and_cooking", "health_and_wellness"],
        subcategory_shares: { food_and_cooking__recipes: 0.5 },
        top_subject_tags: [{ id: "paneer", share: 0.3182 }],
        format_shares: { tutorial_and_how_to: 0.5455, review: 0.1818 },
        intent_shares: { teach: 0.6, inform: 0.25, entertain: 0.15 },
        intent_posts: 20,
        language_shares: { english: 0.5833, hinglish: 0.25, hindi: 0.1667 },
        commercial_shares: { organic: 0.9167, brand_sponsored: 0.0833 },
        sponsored_share: 0.0833,
        human_corrected: 0,
        sufficient_support: !few,
        computed_at: "2026-11-21T10:00:00+00:00",
      },
      run: {
        requested_at: "2026-11-21T09:58:00+00:00",
        completed_at: "2026-11-21T10:00:00+00:00",
        outcome: "completed",
      },
    });
  }),
  // POST /creators/{id}/content-analysis/run: the mock summary is always up to date.
  http.post(url("/creators/:creatorId/content-analysis/run"), async ({ params }) => {
    await delay(150);
    return HttpResponse.json({ creator_id: String(params.creatorId), status: "up_to_date", run: null });
  }),
];

export const handlers = [
  ...brandHandlers,
  ...brandConnectionHandlers,
  ...campaignHandlers,
  ...creatorHandlers,
  ...taxonomyHandlers,
  ...contentAnalysisHandlers,
];
