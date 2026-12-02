// Adapted from Mohit's tests/creatorModelSummary.test.tsx to the 0015 summary shape.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { AxiosResponse } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

import { CreatorModelSummary } from "@/pages/dashboard/creator-setup/profile/CreatorModelSummary";
import { creatorService } from "@/services/Creators/creatorService";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type {
  ContentAnalysisRun,
  ContentAnalysisRunRequest,
  ContentModel,
  CreatorContentAnalysis,
} from "@/types/creatorAnalysis";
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
    term("commercial_intent", "brand_sponsored", "Brand-sponsored"),
    term("subcategory", "food_and_cooking__recipes", "Recipes"),
    term("subject_tag", "paneer", "Paneer"),
    term("editorial_format", "tutorial_and_how_to", "Tutorial & how-to"),
    term("intent", "teach", "Teach"),
    term("intent", "inform", "Inform"),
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
    commercial_shares: { organic: 0.9, brand_sponsored: 0.1 },
    sponsored_share: 0.05,
    human_corrected: 0,
    sufficient_support: true,
    computed_at: "2026-11-21T10:00:00+00:00",
  },
  run: null,
  ...overrides,
});
const respond = (data: CreatorContentAnalysis) =>
  vi
    .spyOn(creatorService, "getAnalysis")
    .mockResolvedValue({ data } as AxiosResponse<CreatorContentAnalysis>);
// Requested just now: the worker is still within its usual minute or two.
const openRun: ContentAnalysisRun = {
  requested_at: new Date().toISOString(),
  completed_at: null,
  outcome: null,
};
let requestRun: MockInstance<typeof creatorService.requestAnalysis>;

beforeEach(() => {
  vi.spyOn(taxonomyService, "get").mockResolvedValue({ data: taxonomy } as AxiosResponse<Taxonomy>);
  requestRun = vi.spyOn(creatorService, "requestAnalysis").mockResolvedValue({
    data: { creator_id: "fixture", status: "queued", run: openRun },
  } as AxiosResponse<ContentAnalysisRunRequest>);
});
afterEach(() => vi.restoreAllMocks());

describe("creator model summary", () => {
  it("shows areas and shares with taxonomy names, and changes no profile field", async () => {
    const update = vi.spyOn(creatorService, "update");
    const get = respond(analysis());
    render(<CreatorModelSummary creatorId="fixture" />);
    // v9 B04: the card is "Your content areas"; each area shows its share and post count.
    expect(await screen.findByText("Food & cooking · 13 posts")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Your content areas" })).toBeInTheDocument();
    expect(screen.getByText("Health & wellness · 5 posts")).toBeInTheDocument();
    expect(screen.getByText(/An area needs at least 10% of your posts and 3 posts\. 0 posts/)).toBeInTheDocument();
    expect(screen.getByText("English")).toBeInTheDocument();
    expect(screen.getByText("70%")).toBeInTheDocument();
    // Commercial intent: Output02's whole mix, organic included, largest first.
    expect(screen.getByRole("heading", { name: "Commercial intent of your posts" })).toBeInTheDocument();
    const organic = screen.getByText("Organic");
    const sponsored = screen.getByText("Brand-sponsored");
    expect(organic.compareDocumentPosition(sponsored) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText(/From 20 posts · 18 read · 1 too short to tell · updated/)).toBeInTheDocument();
    expect(screen.getByText(/5% of posts look like high-confidence sponsored/)).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith(expect.any(AbortSignal), "fixture");
    expect(update).not.toHaveBeenCalled();
  });

  it("shows the subcategory, topic, format and intent mixes next to category, language and commercial intent", async () => {
    const base = analysis();
    respond({
      ...base,
      summary: {
        ...base.summary!,
        subcategory_shares: { food_and_cooking__recipes: 0.5 },
        top_subject_tags: [{ id: "paneer", share: 0.3182 }],
        format_shares: { tutorial_and_how_to: 0.6, unboxing_and_setup: 0.1 },
        intent_shares: { teach: 0.7, inform: 0.3 },
        intent_posts: 15,
      },
    });
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("heading", { name: "Subcategories in your posts" })).toBeInTheDocument();
    expect(screen.getByText("Recipes")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Topics in your posts" })).toBeInTheDocument();
    expect(screen.getByText("Paneer")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Content formats you use" })).toBeInTheDocument();
    expect(screen.getByText("Tutorial & how-to")).toBeInTheDocument();
    expect(screen.getByText("unboxing and setup")).toBeInTheDocument(); // no taxonomy name: the id, readably
    expect(screen.getByRole("heading", { name: "What your posts are for" })).toBeInTheDocument();
    expect(screen.getByText("Teach")).toBeInTheDocument();
    expect(screen.getByText("Inform")).toBeInTheDocument();
  });

  it("hides the format and intent groups for a summary stored before they were summarised", async () => {
    respond(analysis()); // no format_shares, intent_shares: the older stored shape
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("heading", { name: "Topics in your posts" })).toBeInTheDocument();
    expect(screen.getByText("No topics predicted yet.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Content formats you use" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "What your posts are for" })).not.toBeInTheDocument();
  });

  it("is not added to the compact card", async () => {
    const base = analysis();
    respond({ ...base, summary: { ...base.summary!, format_shares: { tutorial_and_how_to: 1 } } });
    render(<CreatorModelSummary creatorId="fixture" compact />);
    await screen.findByText("Food & cooking · 13 posts");
    expect(screen.queryByRole("heading", { name: "Content formats you use" })).not.toBeInTheDocument();
  });

  it("marks a summary from candidate models as a preview, and not when all are active", async () => {
    respond(analysis());
    const { unmount } = render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("Preview · models under review")).toBeInTheDocument();
    expect(screen.getByText("Not used for matching yet")).toBeInTheDocument();
    unmount();
    respond(
      analysis({
        usable_for_matching: true,
        models: [model("OUTPUT01", "active"), model("LANGUAGE", "active")],
      }),
    );
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("Brand-sponsored")).toBeInTheDocument();
    expect(screen.queryByText("Preview · models under review")).not.toBeInTheDocument();
    expect(screen.queryByText("Not used for matching yet")).not.toBeInTheDocument();
  });

  it("falls back to readable ids when the taxonomy cannot be loaded", async () => {
    vi.spyOn(taxonomyService, "get").mockRejectedValue(new Error("offline"));
    respond(analysis());
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("brand sponsored")).toBeInTheDocument();
    expect(screen.getByText("food and cooking · 13 posts")).toBeInTheDocument();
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

  it("asks for a run once when the posts are not analysed, and shows it running", async () => {
    const get = vi
      .spyOn(creatorService, "getAnalysis")
      .mockResolvedValueOnce({
        data: analysis({ status: "pending", models: [], summary: null }),
      } as AxiosResponse<CreatorContentAnalysis>)
      .mockResolvedValue({
        data: analysis({ status: "pending", models: [], summary: null, run: openRun }),
      } as AxiosResponse<CreatorContentAnalysis>);
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText(/Analysing your posts/)).toBeInTheDocument();
    expect(requestRun).toHaveBeenCalledTimes(1);
    expect(requestRun).toHaveBeenCalledWith(expect.any(AbortSignal), "fixture");
    expect(get.mock.calls.length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/waiting to be processed/)).not.toBeInTheDocument();
  });

  it("a request nobody picked up for over 5 minutes shows as queued, not analysing", async () => {
    const waiting = { ...openRun, requested_at: new Date(Date.now() - 6 * 60 * 1000).toISOString() };
    respond(analysis({ status: "pending", models: [], summary: null, run: waiting }));
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText(/in the queue for analysis/)).toBeInTheDocument();
    expect(screen.queryByText(/Analysing your posts/)).not.toBeInTheDocument();
    expect(requestRun).not.toHaveBeenCalled();
  });

  it("does not ask for a run when the summary is up to date", async () => {
    respond(analysis());
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("Brand-sponsored")).toBeInTheDocument();
    expect(requestRun).not.toHaveBeenCalled();
  });

  it("explains a failed run and asks again from Refresh insights", async () => {
    const failed = { ...openRun, completed_at: "2026-11-22T10:01:00+00:00", outcome: "failed" as const };
    respond(analysis({ status: "pending", models: [], summary: null, run: failed }));
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText(/couldn't analyse your posts/)).toBeInTheDocument();
    await waitFor(() => expect(requestRun).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "Refresh insights" }));
    await waitFor(() => expect(requestRun).toHaveBeenCalledTimes(2));
  });

  it("shows the pending copy and re-reads every 15 seconds while a run is open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const get = respond(analysis({ status: "pending", models: [], summary: null, run: openRun }));
      render(<CreatorModelSummary creatorId="fixture" />);
      expect(
        await screen.findByText(/Analysing your posts… This usually takes under 5 minutes/),
      ).toBeInTheDocument();
      const before = get.mock.calls.length;
      await vi.advanceTimersByTimeAsync(14_000);
      expect(get.mock.calls.length).toBe(before);
      await vi.advanceTimersByTimeAsync(1_000);
      expect(get.mock.calls.length).toBe(before + 1);
      expect(requestRun).not.toHaveBeenCalled(); // a run is already open
    } finally {
      vi.useRealTimers();
    }
  });

  it("tells a creator with no posts there is nothing to analyse, and stops polling", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      requestRun.mockResolvedValue({
        data: { creator_id: "fixture", status: "no_posts", run: null },
      } as AxiosResponse<ContentAnalysisRunRequest>);
      const get = respond(analysis({ status: "pending", models: [], summary: null }));
      render(<CreatorModelSummary creatorId="fixture" />);
      expect(await screen.findByText("No posts to analyse yet")).toBeInTheDocument();
      expect(screen.queryByText(/waiting to be processed/)).not.toBeInTheDocument();
      expect(screen.queryByText(/Analysing your posts/)).not.toBeInTheDocument();
      const settled = get.mock.calls.length;
      await vi.advanceTimersByTimeAsync(60_000);
      expect(get.mock.calls.length).toBe(settled);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the no-posts state after a run that found none", async () => {
    const noPosts = {
      ...openRun,
      completed_at: "2026-11-22T10:01:00+00:00",
      outcome: "no_posts" as const,
    };
    respond(analysis({ status: "pending", models: [], summary: null, run: noPosts }));
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("No posts to analyse yet")).toBeInTheDocument();
  });

  it("hides a disabled integration", async () => {
    respond(analysis({ status: "disabled", models: [], summary: null }));
    const { container } = render(<CreatorModelSummary creatorId="fixture" />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});

describe("the creator's own edits and top posts", () => {
  const withTopPosts = (): CreatorContentAnalysis => {
    const base = analysis();
    return analysis({
      summary: { ...base.summary!, top_subject_tags: [{ id: "paneer", share: 0.32 }] },
      top_posts: [
        {
          id: "p1",
          platform: "YOUTUBE",
          external_content_id: "x",
          media_type: null,
          caption: "My best paneer tikka",
          published_at: "2026-11-03T10:00:00+00:00",
          url: "https://youtube.example/watch?v=x",
          view_count: 12000,
          like_count: 840,
          comment_count: 12,
          share_count: null,
          organic_or_sponsored: "ORGANIC",
          data_provenance: "OAUTH_API",
        } as unknown as NonNullable<CreatorContentAnalysis["top_posts"]>[number],
      ],
    });
  };

  it("shows the top posts with a real date, under the topics group", async () => {
    respond(withTopPosts());
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByRole("heading", { name: "Your top 3 posts" })).toBeInTheDocument();
    expect(screen.getByText("My best paneer tikka")).toBeInTheDocument();
    expect(screen.getByText("12K views · 840 likes · 12 comments · 3 Nov 2026")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open post" })).toHaveAttribute(
      "href",
      "https://youtube.example/watch?v=x",
    );
    // Topics are on the card now (they also still fill the profile); this fixture has none.
    expect(screen.getByRole("heading", { name: "Topics in your posts" })).toBeInTheDocument();
  });

  it("removing a category saves the edits, shows the answer and tells the page", async () => {
    respond(withTopPosts());
    const base = analysis();
    const save = vi.spyOn(creatorService, "saveAnalysisEdits").mockResolvedValue({
      data: analysis({
        summary: {
          ...base.summary!,
          category_shares: { food_and_cooking: 1 },
          content_areas: ["food_and_cooking"],
        },
        edits: { added_categories: [], removed_categories: ["health_and_wellness"] },
      }),
    } as AxiosResponse<CreatorContentAnalysis>);
    const changed = vi.fn();
    render(<CreatorModelSummary creatorId="fixture" onProfileFieldsChanged={changed} />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove Health & wellness" }));
    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(expect.any(AbortSignal), "fixture", {
        added_categories: [],
        removed_categories: ["health_and_wellness"],
      }),
    );
    expect(await screen.findByRole("button", { name: "Put back Health & wellness" })).toBeInTheDocument();
    expect(screen.queryByText(/Health & wellness · \d+ posts/)).not.toBeInTheDocument();
    expect(screen.getByText("100%")).toBeInTheDocument();
    expect(changed).toHaveBeenCalled();
  });

  it("shows a category the creator added as added by them", async () => {
    const base = analysis();
    respond(
      analysis({
        summary: {
          ...base.summary!,
          category_shares: { food_and_cooking: 0.665, health_and_wellness: 0.285, travel: 0.05 },
          content_areas: ["food_and_cooking", "health_and_wellness", "travel"],
          category_sources: { food_and_cooking: "model", health_and_wellness: "model", travel: "creator" },
        },
      }),
    );
    render(<CreatorModelSummary creatorId="fixture" />);
    expect(await screen.findByText("travel · added by you")).toBeInTheDocument();
    expect(screen.getByText("5%")).toBeInTheDocument();
  });

  it("is read-only in the compact card", async () => {
    respond(withTopPosts());
    render(<CreatorModelSummary creatorId="fixture" compact />);
    expect(await screen.findByText(/Food & cooking/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Your top 3 posts")).not.toBeInTheDocument();
  });
});
