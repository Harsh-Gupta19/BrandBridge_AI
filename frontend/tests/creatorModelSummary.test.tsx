import { render, screen, waitFor, within } from "@testing-library/react";
import type { AxiosResponse } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CreatorModelSummary } from "@/pages/dashboard/creator-setup/profile/CreatorModelSummary";
import { creatorService } from "@/services/Creators/creatorService";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { CreatorAnalysisSnapshot } from "@/types/creatorAnalysis";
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
    term("language", "english", "English"),
    term("language", "hindi", "Hindi"),
    term("commercial_intent", "organic", "Organic"),
  ],
};

const snapshot: CreatorAnalysisSnapshot = {
  creator_id: "fixture",
  status: "ready",
  computed_at: null,
  stale: false,
  summary: {
    outputs: {
      "01": {
        total_posts: 20,
        completed_posts: 20,
        status_counts: { completed: 20 },
        category: {
          denominator: 20,
          labels: [{ id: "food_and_cooking", count: 20, percentage: 100 }],
        },
      },
      "03": {
        total_posts: 20,
        completed_posts: 18,
        status_counts: { completed: 18, failed: 2 },
        language_group: {
          denominator: 18,
          labels: [
            { id: "english", count: 12, percentage: 66.6667 },
            { id: "hindi", count: 6, percentage: 33.3333 },
          ],
        },
      },
      "02": {
        total_posts: 20,
        completed_posts: 10,
        status_counts: { completed: 10, pending: 10 },
        commercial_intent: {
          denominator: 10,
          labels: [{ id: "organic", count: 10, percentage: 100 }],
        },
      },
    },
  },
};
beforeEach(() => {
  vi.spyOn(taxonomyService, "get").mockResolvedValue({
    data: taxonomy,
  } as AxiosResponse<Taxonomy>);
});
afterEach(() => vi.restoreAllMocks());

describe("creator content insights", () => {
  it("shows stored mixes and independent coverage, without a profile update", async () => {
    const update = vi.spyOn(creatorService, "update");
    const get = vi
      .spyOn(creatorService, "getAnalysis")
      .mockResolvedValue({ data: snapshot } as AxiosResponse<CreatorAnalysisSnapshot>);
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("Organic")).toBeInTheDocument();
    expect(screen.getByText("18 of 20 posts completed")).toBeInTheDocument();
    expect(screen.getByText("10 of 20 posts completed")).toBeInTheDocument();
    expect(screen.getByText("12 posts · 66.7%")).toBeInTheDocument();
    expect(screen.getByText("Food & cooking")).toBeInTheDocument();
    expect(screen.getByText("English")).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith(expect.any(AbortSignal), "fixture");
    expect(update).not.toHaveBeenCalled();
  });
  it("falls back to readable ids when the taxonomy cannot be loaded", async () => {
    vi.spyOn(taxonomyService, "get").mockRejectedValue(new Error("offline"));
    vi.spyOn(creatorService, "getAnalysis").mockResolvedValue({
      data: snapshot,
    } as AxiosResponse<CreatorAnalysisSnapshot>);
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("food and cooking")).toBeInTheDocument();
    expect(screen.getByText("organic")).toBeInTheDocument();
  });
  it("hides a disabled integration", async () => {
    vi.spyOn(creatorService, "getAnalysis").mockResolvedValue({
      data: { ...snapshot, status: "disabled", summary: null },
    } as AxiosResponse<CreatorAnalysisSnapshot>);
    const { container } = render(<CreatorModelSummary creatorId="fixture" />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
  it("labels old summaries as stale", async () => {
    vi.spyOn(creatorService, "getAnalysis").mockResolvedValue({
      data: { ...snapshot, status: "stale", stale: true },
    } as AxiosResponse<CreatorAnalysisSnapshot>);
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("status")).toHaveTextContent("last summary");
  });
});

it("keeps one findings heading and respects visible fields and chart preferences", async () => {
  const full = structuredClone(snapshot);
  const mix = (id: string) => ({ denominator: 20, labels: [{ id, count: 20, percentage: 100 }] });
  Object.assign(full.summary!.outputs["01"], {
    subcategory: mix("food_and_cooking__recipes"),
    subject_tags: mix("meal_prep"),
    editorial_format: mix("tutorial_and_how_to"),
    intent: mix("teach"),
  });
  Object.assign(full.summary!.outputs["03"], { script: mix("Latin"), iso_languages: mix("en") });
  Object.assign(full.summary!.outputs["02"], {
    confidence_bands: { high: 4, medium: 2, low: 4 },
    high_band_sponsored: { count: 4, denominator: 10, percentage: 40 },
  });
  vi.spyOn(creatorService, "getAnalysis").mockResolvedValue({
    data: full,
  } as AxiosResponse<CreatorAnalysisSnapshot>);
  render(<CreatorModelSummary creatorId="fixture" />);
  expect(await screen.findByText("Organic")).toBeInTheDocument();
  expect(screen.queryByText("food and cooking › recipes")).not.toBeInTheDocument();
  expect(screen.queryByText("meal prep")).not.toBeInTheDocument();
  expect(
    screen.getAllByRole("heading", { name: "What we found in your recent posts" }),
  ).toHaveLength(1);
  expect(screen.queryByRole("heading", { name: "Content insights" })).not.toBeInTheDocument();
  for (const label of [
    "Category mix",
    "Language mix",
    "Commercial mix",
    "Commercial confidence bands",
  ]) {
    expect(screen.getByRole("heading", { name: label })).toBeInTheDocument();
  }
  for (const name of [
    "Subcategories",
    "Subject tags",
    "Editorial formats",
    "Intent",
    "Script mix",
    "Language-code coverage",
  ]) {
    expect(screen.queryByRole("heading", { name })).not.toBeInTheDocument();
  }
  for (const name of ["Category mix", "Language mix", "Commercial mix"]) {
    const section = screen.getByRole("heading", { name }).closest("section")!;
    expect(within(section).getAllByRole("progressbar").length).toBeGreaterThan(0);
  }
  expect(screen.getAllByRole("progressbar")).toHaveLength(4);
  expect(screen.getByText(/4 high-confidence sponsored candidates/)).toBeInTheDocument();
});
