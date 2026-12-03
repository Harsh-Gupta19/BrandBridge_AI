import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { STORY } from "@/features/monastery/data/map";
import { parseHashtags, TRY_EXAMPLES } from "@/features/monastery/data/tryCaption";
import type { ExampleTrace, MapSection } from "@/features/monastery/data/types";
import { VIEWS } from "@/features/monastery/data/views";
import { TryView } from "@/features/monastery/views/TryView";

// ---- Synthetic fixtures only ----

const map: MapSection = {
  nodes: STORY.map((id) => ({ id, label: id, group: "model", text: "", links: [] })),
  edges: [{ from: "caption", to: "preprocess_v2" }],
  notes: [],
};

const trace: ExampleTrace = {
  platform: "instagram",
  notes: ["Your caption, run through the selected pipeline."],
  path: ["caption", "preprocess_v2", "category"],
  steps: [
    { node: "caption", platform: "instagram", text: "A typed synthetic caption" },
    {
      node: "preprocess_v2",
      removed_lines: [],
      links: [],
      hashtags: { content_segmented: [], generic: [], disclosure: [] },
      handles_masked: 0,
      tags_section: [],
      links_section: [],
      tokens: 9,
      max_tokens: 256,
      cut: null,
      model_input: "query: A typed synthetic caption",
      language_input: "A typed synthetic caption",
    },
    {
      node: "category",
      component: "A",
      final: {
        label: "travel",
        confidence: 0.88,
        abstain: false,
        decided_by: "MODEL",
        component: "A",
      },
      top3_raw: [
        ["travel", 0.86],
        ["food_and_cooking", 0.1],
        ["other", 0.04],
      ],
    },
  ],
  final: {
    category: {
      label: "travel",
      confidence: 0.88,
      abstain: false,
      decided_by: "MODEL",
      component: "A",
    },
    commercial_intent: {
      label: "brand_sponsored",
      confidence: 1,
      abstain: false,
      decided_by: "RULE",
      component: "A",
    },
  },
};

afterEach(() => vi.unstubAllGlobals());

describe("Try a caption", () => {
  it("exists in dev mode, parses hashtags and offers the three synthetic examples", () => {
    expect(VIEWS).toContain("try");
    expect(parseHashtags("#food, travel  #reels")).toEqual(["food", "travel", "reels"]);
    expect(parseHashtags("  ")).toBeUndefined();
    expect(TRY_EXAMPLES.map((e) => e.id)).toEqual(["ghatkopar", "wt01", "wt04"]);
  });

  it("says the server is not running, with the start command", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    render(<TryView map={map} />);
    await userEvent.type(
      screen.getByRole("textbox", { name: "Caption" }),
      "A typed synthetic caption",
    );
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("Server not running")).toBeInTheDocument();
    expect(screen.getByText("npm run monastery:try")).toBeInTheDocument();
  });

  it("shows the 7-label summary and walks the caption's path", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(trace), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<TryView map={map} />);
    await userEvent.click(screen.getByRole("button", { name: "Skincare with #ad" }));
    expect((screen.getByRole("textbox", { name: "Caption" }) as HTMLTextAreaElement).value).toMatch(
      /skincare/i,
    );
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("The 7 labels")).toBeInTheDocument();
    expect(screen.getByText("brand sponsored")).toBeInTheDocument();
    const sent = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(sent.platform).toBe("instagram");
    expect(sent.hashtags).toContain("ad");
    expect(screen.getByText("Step 1 of 3: caption")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("query: A typed synthetic caption")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "category" }));
    expect(screen.getByText("Step 3 of 3: category")).toBeInTheDocument();
  });

  it("draws a v1.1 trace: a cut input and category via S2 from C1", async () => {
    const v11: ExampleTrace = {
      ...trace,
      steps: [
        trace.steps[0],
        { ...trace.steps[1], cut: null, truncated: true },
        {
          ...trace.steps[2],
          component: "C1",
          final: { ...trace.final.category, component: "C1" },
          s2: "Category = the parent of C1's subcategory (rule S2).",
        },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(v11), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    render(<TryView map={map} />);
    await userEvent.type(screen.getByRole("textbox", { name: "Caption" }), "A long caption");
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    await userEvent.click(await screen.findByRole("button", { name: "Next" }));
    expect(screen.getByText(/the end of the input was cut/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(
      screen.getByText("Category = the parent of C1's subcategory (rule S2)."),
    ).toBeInTheDocument();
  });
});
