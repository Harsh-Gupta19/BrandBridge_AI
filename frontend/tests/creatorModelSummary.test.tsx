// Adapted from Mohit's tests/creatorModelSummary.test.tsx to the 0015 summary shape.
import { render, screen, waitFor } from "@testing-library/react";
import type { AxiosResponse } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CreatorModelSummary } from "@/pages/dashboard/creator-setup/profile/CreatorModelSummary";
import { creatorService } from "@/services/Creators/creatorService";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { ContentModel, CreatorContentAnalysis } from "@/types/creatorAnalysis";
import type { Taxonomy, TaxonomyKind } from "@/types/taxonomy";

// Stored labels are taxonomy ids; GET /taxonomy supplies the display names.
const term = (kind: TaxonomyKind, term_id: string, name: string) => ({
  kind,
  term_id,
  name,
  parent_id: null,
  definition: null,
  iso_codes: [],
  selectable: true,
  sort_order: 0,
});
const taxonomy: Taxonomy = {
  taxonomy_version: "1.1-draft",
  terms: [
    term("category", "food_and_cooking", "Food & cooking"),
    term("category", "health_and_wellness", "Health & wellness"),
    term("language", "english", "English"),
    term("language", "hindi", "Hindi"),
    term("commercial_intent", "organic", "Organic"),
  ],
};
const model = (output_type: ContentModel["output_type"], status: ContentModel["status"]) => ({
  output_type,
  model_version_id: output_type,
  model_version: `fixture/${output_type}`,
  status,
});
const analysis = (overrides: Partial<CreatorContentAnalysis> = {}): CreatorContentAnalysis => ({
  creator_id: "fixture",
  status: "ready",
  is_stale: false,
  stale_reasons: [],
  usable_for_matching: false,
  models: [model("OUTPUT01", "candidate"), model("LANGUAGE", "candidate")],
  summary: {
    posts: { total: 20, completed: 18, gated: 1, failed: 1, pending: 0 },
    category_shares: { food_and_cooking: 0.7, health_and_wellness: 0.3 },
    content_areas: ["food_and_cooking", "health_and_wellness"],
    subcategory_shares: {},
    top_subject_tags: [],
    language_shares: { english: 0.65, hindi: 0.35 },
    commercial_shares: { organic: 1 },
    sponsored_share: 0.05,
    human_corrected: 0,
    sufficient_support: true,
    computed_at: "2026-11-21T10:00:00+00:00",
  },
  ...overrides,
});
const respond = (data: CreatorContentAnalysis) =>
  vi
    .spyOn(creatorService, "getAnalysis")
    .mockResolvedValue({ data } as AxiosResponse<CreatorContentAnalysis>);

beforeEach(() => {
  vi.spyOn(taxonomyService, "get").mockResolvedValue({ data: taxonomy } as AxiosResponse<Taxonomy>);
});
afterEach(() => vi.restoreAllMocks());

describe("creator model summary", () => {
  it("shows areas and shares with taxonomy names, and changes no profile field", async () => {
    const update = vi.spyOn(creatorService, "update");
    const get = respond(analysis());
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("Organic")).toBeInTheDocument();
    expect(screen.getAllByText("Food & cooking")).toHaveLength(2); // area chip + share bar
    expect(screen.getByText("English")).toBeInTheDocument();
    expect(screen.getByText("70%")).toBeInTheDocument();
    expect(screen.getByText(/18 of 20 posts analysed/)).toBeInTheDocument();
    expect(screen.getByText(/5% of posts look like high-confidence sponsored/)).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith(expect.any(AbortSignal), "fixture");
    expect(update).not.toHaveBeenCalled();
  });

  it("marks a summary from candidate models as a preview, and not when all are active", async () => {
    respond(analysis());
    const { unmount } = render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("note")).toHaveTextContent("Preview from models under review");
    unmount();
    respond(
      analysis({
        usable_for_matching: true,
        models: [model("OUTPUT01", "active"), model("LANGUAGE", "active")],
      }),
    );
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("Organic")).toBeInTheDocument();
    expect(screen.queryByText("Preview from models under review")).not.toBeInTheDocument();
  });

  it("falls back to readable ids when the taxonomy cannot be loaded", async () => {
    vi.spyOn(taxonomyService, "get").mockRejectedValue(new Error("offline"));
    respond(analysis());
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("organic")).toBeInTheDocument();
    expect(screen.getAllByText("food and cooking")).toHaveLength(2);
  });

  it("explains few posts, no areas, pending and stale states", async () => {
    const base = analysis();
    respond(
      analysis({
        status: "stale",
        is_stale: true,
        stale_reasons: ["waiting_for_reprocessing"],
        summary: { ...base.summary!, content_areas: [], sufficient_support: false },
      }),
    );
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("status")).toHaveTextContent("edited posts are analysed again");
    expect(screen.getByText(/only a few analysed posts/)).toBeInTheDocument();
    expect(screen.getByText("No single topic stands out yet.")).toBeInTheDocument();
  });

  it("shows pending without a summary", async () => {
    respond(analysis({ status: "pending", models: [], summary: null }));
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("status")).toHaveTextContent("waiting to be processed");
  });

  it("hides a disabled integration", async () => {
    respond(analysis({ status: "disabled", models: [], summary: null }));
    const { container } = render(<CreatorModelSummary creatorId="fixture" />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
