import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { parseRoute, routeHash } from "@/features/monastery/data/routes";
import { FinalChoice } from "@/features/monastery/views/final/FinalChoice";
import { TryCampaign } from "@/features/monastery/views/final/TryCampaign";

afterEach(() => vi.unstubAllGlobals());

describe("Final choice and Try a campaign", () => {
  it("routes the Final choice and Try a campaign", () => {
    expect(parseRoute("#/experiments/final/try")).toEqual({ kind: "try" });
    expect(routeHash({ kind: "try" })).toBe("#/experiments/final/try");
    expect(parseRoute("#/experiments/final")).toMatchObject({ kind: "experiment", id: "final" });
  });

  it("shows the formula, the evidence and a link to Try a campaign", async () => {
    render(<FinalChoice />);
    expect(await screen.findByText(/0\.65 × today's brand side/)).toBeInTheDocument();
    expect(screen.getByText(/replicated on the one-time test/)).toBeInTheDocument();
    expect(screen.getByText(/per-campaign CA cache — required/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Try a campaign/ })).toHaveAttribute(
      "href",
      "#/experiments/final/try",
    );
  });

  it("explains that Try a campaign is dev only when the pack is missing", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response("", { status: 404 }))),
    );
    render(<TryCampaign />);
    expect(await screen.findByText(/Dev only: the private pack is not loaded/)).toBeInTheDocument();
    expect(screen.getByText(/scripts\/monastery_try_pack\.py/)).toBeInTheDocument();
  });
});

// A synthetic pack: 11 creators; ten post in subcategory "a", one (Zed) in "b". The campaign wants "a".
function syntheticPack() {
  const share = (v: string) => ({ sums: { [v]: 10 }, total: 10, n: 10 });
  const empty = { sums: {}, total: 0, n: 0 };
  const creators: Record<string, unknown> = {};
  const pool = [];
  for (let i = 0; i < 11; i++) {
    const zed = i === 10;
    const key = `r${i}`;
    creators[key] = {
      name: zed ? "Zed" : `Creator ${i}`,
      captions: [],
      evidence: {
        subcategory: share(zed ? "b" : "a"),
        editorial_formats: empty,
        intent: empty,
        commercial_intent: empty,
        subject_tags: { sets: [], n: 0 },
      },
    };
    const ca = zed ? 0 : 1;
    const sb = 0.65 * (0.5 - i * 0.01) + 0.35 * ca;
    pool.push({
      creator: key,
      hy_rank: i + 1,
      hynp_rank: i + 1,
      b0_rank: i + 1,
      cf2_rank: i + 1,
      hy_sb: sb,
      b0_sb: 0.5,
      sc: 0.8,
      gate: true,
      cf2: { sb, sc: 0.8, gate: true },
      ca,
      components: {
        sub: ca,
        best_post: null,
        format: null,
        intent: null,
        commercial: null,
        tags: null,
      },
      best_post: null,
      no_posts: false,
      ratings: {},
    });
  }
  const options = (ids: string[]) =>
    ids.map((id) => ({ id, name: id.toUpperCase(), parent: null }));
  return {
    private: true,
    kind: "monastery_try_pack_v1",
    generated_at: "2026-12-03",
    weights: {
      ca_components: {
        sub: 0.3,
        best_post: 0.25,
        format: 0.15,
        intent: 0.1,
        commercial: 0.1,
        tags: 0.1,
      },
      hy: { b0_brand_share: 0.65, ca_share: 0.35 },
      gate: 0.5,
      neutral_ca: 0.5,
    },
    taxonomy: {
      subcategories: options(["a", "b"]),
      formats: [],
      intents: [],
      subject_tags: [],
      commercial_intents: [],
    },
    creators,
    card_words: { a: "Aaa", b: "Bee" },
    campaigns: [
      {
        key: "v01",
        in_viewer: false,
        category: "travel",
        objective: "AWARENESS",
        gold: false,
        header: {
          title: "Synthetic campaign",
          facts: {
            objective: "CONSIDERATION",
            platforms: "INSTAGRAM",
            content: "POST",
            languages: "en",
          },
          constraints: null,
          brief: "Line one of the brief.\nLine two.\nLine three.\nLine four.",
          deliverables: "1 post",
          requirements_box: [
            { label: "Subcategories", text: "Aaa", field: "subcategories" },
            { label: "Languages", text: "English", field: "language_groups" },
          ],
          offered: 5000,
        },
        requirements: {
          subcategories: ["a"],
          formats_wanted: [],
          formats_not_wanted: [],
          intents: [],
          subject_tags: [],
          commercial_intents: [],
        },
        pool,
      },
    ],
  };
}

describe("Try a campaign with a pack", () => {
  it("recomputes HY-NP live, shows what moved, and resets", async () => {
    const pack = syntheticPack();
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response(JSON.stringify(pack)))),
    );
    const user = (await import("@testing-library/user-event")).default.setup();
    render(<TryCampaign />);
    expect(
      await screen.findByText(/the HY \+ no-posts list is the experiment's own/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove A" }));
    await user.selectOptions(screen.getByLabelText("Subcategories"), "b");
    expect(screen.getByText(/Zed: rank 11 → 1; CA 0\.000 → 1\.000/)).toBeInTheDocument();
    expect(screen.getByText("Left the top 10")).toBeInTheDocument();
    // the header shows the original struck through, the edited value and an "edited" chip
    expect(screen.getByText("Synthetic campaign")).toBeInTheDocument();
    expect(screen.getByText("Aaa", { selector: "s" })).toBeInTheDocument();
    expect(screen.getByText("Bee")).toBeInTheDocument();
    expect(screen.getByText("edited")).toBeInTheDocument();
    expect(screen.getByText(/₹5,000 \(used by the budget filter\)/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show full brief" }));
    expect(screen.getByRole("button", { name: "Show less" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Reset to original/ }));
    expect(screen.getByText(/the HY \+ no-posts list is the experiment's own/)).toBeInTheDocument();
    expect(screen.queryByText("edited")).not.toBeInTheDocument();
  });
});
