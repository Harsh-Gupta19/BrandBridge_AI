import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { loadPrivatePack } from "@/features/monastery/data/privatePack";
import {
  filterSamples,
  fromPack,
  fromSynthetic,
  labelsOf,
  NO_FILTER,
  wrongCount,
} from "@/features/monastery/data/samples";
import type {
  Example,
  PackPost,
  Phase6Detail,
  Phase8Detail,
  PrivatePack,
  SnapshotV10,
  WalkPost,
} from "@/features/monastery/data/types";
import { viewFromHash } from "@/features/monastery/data/views";
import { AblationsView } from "@/features/monastery/views/details/AblationsView";
import { CostView } from "@/features/monastery/views/details/CostView";
import { ExtensibilityView } from "@/features/monastery/views/details/ExtensibilityView";
import { SamplesView } from "@/features/monastery/views/SamplesView";
import { WalkthroughView } from "@/features/monastery/views/WalkthroughView";

// ---- Synthetic fixtures only ----

const examples: Example[] = [
  {
    ref: "ex01",
    platform: "INSTAGRAM",
    provenance: "SYNTHETIC",
    text: "Weekend in the hills, chai and rain",
    gold: { category: "travel", language: "english" },
    predicted: {
      category: { system: "A", label: "travel" },
      language: { system: "A", label: "hinglish" },
    },
  },
  {
    ref: "ex02",
    platform: "YOUTUBE",
    provenance: "SYNTHETIC",
    text: "Budget phone review",
    gold: { category: "tech_and_gadgets", language: "english" },
    predicted: {
      category: { system: "A", label: "tech_and_gadgets" },
      language: { system: "A", label: "english" },
    },
  },
];

const packPost = (id: string, right: boolean): PackPost => ({
  id,
  platform: "YOUTUBE",
  provenance: "public",
  caption: `Synthetic pack caption ${id}`,
  body: "body",
  removed: [],
  links: [],
  tags: { content: [], generic: [], disclosure: [] },
  model_input: `query: synthetic ${id}`,
  truncated: false,
  tokens: 12,
  body_tokens: 8,
  language_input: "synthetic",
  selection: right ? "all_right" : "error_mix",
  results: {
    category: {
      kind: "single",
      family: "A",
      decided_by: "MODEL",
      predicted: "food_and_cooking",
      gold: right ? "food_and_cooking" : "travel",
      right,
      confidence: 0.8,
      abstain: false,
      top3: [],
    },
    subject_tags: {
      kind: "multi",
      family: "C1",
      decided_by: "MODEL",
      predicted: ["street_food"],
      gold: ["street_food"],
      right: true,
      top3: [],
    },
  },
});

const walk = (ref: string, truncated: boolean): WalkPost => ({
  ref,
  platform: "YOUTUBE",
  provenance: "SYNTHETIC",
  shows: "everything",
  raw: `Raw synthetic caption ${ref}`,
  removed_lines: [{ rule: "subscribe_ask", text: "Subscribe for more!" }],
  links: [{ type: "affiliate", domain: "amzn.to", affiliate: true }],
  hashtags: {
    content: ["streetfood"],
    content_segmented: ["street food"],
    generic: ["viral"],
    disclosure: ["ad"],
    inline: [],
    trailing: ["streetfood", "viral", "ad"],
  },
  handles_masked: 1,
  body: "Cleaned body with @user",
  tags_section: ["ad", "street food"],
  links_section: ["affiliate link"],
  budget: {
    max_tokens: 256,
    tokens_used: truncated ? 255 : 40,
    body_tokens: truncated ? 400 : 20,
    truncated,
    tags_kept: 2,
    links_kept: 1,
  },
  cut: truncated ? { kept_chars: 900, body_chars: 1200, dropped: "the dropped tail" } : null,
  model_input: "query: Cleaned body with @user | Tags: ad, street food | Links: affiliate link",
  language_input: "Cleaned body with",
  gate_unclear: false,
});

const pack: PrivatePack = {
  name: "monastery_examples_pack_v1",
  private: true,
  policy: "D186",
  notes: [],
  counts: {},
  predictions: [packPost("p1", false), packPost("p2", true)],
  walkthrough: [walk("h001", true)],
};

const snapshot = {
  name: "monastery_snapshot_v10",
  phase: 10,
  generated_at: "2026-11-28",
  walkthrough: { notes: [], examples: [walk("wt01", false)] },
  phase2: {
    hand_check: { posts: 150, ok: 150, youtube: 100, instagram: 50 },
    truncation: [
      {
        platform: "youtube",
        split: "train",
        posts: 10,
        body_tokens_median_p90: "1 / 2",
        truncated_128: "1%",
        truncated_256: "35.4%",
        truncated_512: "1%",
      },
    ],
  },
} as unknown as SnapshotV10;

describe("Sample data helpers", () => {
  it("normalises synthetic examples and pack posts and counts wrong cells", () => {
    const syn = fromSynthetic(examples);
    expect(syn[0].results.language?.right).toBe(false);
    expect(wrongCount(syn[0])).toBe(1);
    const real = fromPack(pack.predictions);
    expect(real[0].results.subject_tags?.predicted).toEqual(["street_food"]);
    expect(labelsOf(real, "category")).toEqual(["food_and_cooking", "travel"]);
  });

  it("filters by dimension, label, platform and outcome", () => {
    const syn = fromSynthetic(examples);
    expect(filterSamples(syn, { ...NO_FILTER, outcome: "wrong" }).map((s) => s.id)).toEqual([
      "ex01",
    ]);
    expect(filterSamples(syn, { ...NO_FILTER, outcome: "right" }).map((s) => s.id)).toEqual([
      "ex02",
    ]);
    expect(filterSamples(syn, { ...NO_FILTER, platform: "youtube" }).map((s) => s.id)).toEqual([
      "ex02",
    ]);
    const byLabel = { ...NO_FILTER, dimension: "category", label: "travel" };
    expect(filterSamples(syn, byLabel).map((s) => s.id)).toEqual(["ex01"]);
    const catRight = { ...NO_FILTER, dimension: "category", outcome: "right" as const };
    expect(filterSamples(syn, catRight)).toHaveLength(2);
  });

  it("renames the old examples view and never loads the pack without the dev server", async () => {
    expect(viewFromHash("#examples")).toBe("samples");
    expect(await loadPrivatePack()).toBeNull();
  });
});

describe("Sample data view", () => {
  it("shows synthetic posts with the not-an-estimate banner when there is no pack", async () => {
    render(<SamplesView examples={examples} pack={null} />);
    expect(screen.getByRole("note")).toHaveTextContent(/not an accuracy estimate/);
    expect(screen.queryByRole("radio", { name: /Real validation posts/ })).not.toBeInTheDocument();
    expect(screen.getByText("2 of 2 posts")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Wrong only" }));
    expect(screen.getByText("1 of 2 posts")).toBeInTheDocument();
  });

  it("shows the local pack first, with its own banner and results vs gold", async () => {
    render(<SamplesView examples={examples} pack={pack} />);
    expect(screen.getByRole("note")).toHaveTextContent(/Local only · real validation captions/);
    expect(screen.getByText("query: synthetic p1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /p2/ }));
    expect(screen.getByText("query: synthetic p2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Synthetic" }));
    expect(screen.getByText("2 of 2 posts")).toBeInTheDocument();
  });
});

describe("Sample data note (v11)", () => {
  it("says the synthetic predictions come from the selected systems when the snapshot does", () => {
    render(<SamplesView examples={examples} pack={null} selectedPredictions />);
    expect(screen.getByText(/predictions from the selected systems/)).toBeInTheDocument();
  });
});

describe("Walkthrough view", () => {
  it("steps through one caption like the hand check, with stats beside it", async () => {
    render(<WalkthroughView snapshot={snapshot} pack={pack} />);
    expect(screen.getByText("Raw synthetic caption h001")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("Subscribe for more!")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /7\. 256-token cut/ }));
    expect(screen.getByText("the dropped tail")).toBeInTheDocument();
    expect(screen.getByText("150 / 150")).toBeInTheDocument();
    expect(screen.getByText("35.4%")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Synthetic" }));
    expect(screen.getByText("Raw synthetic caption wt01")).toBeInTheDocument();
  });
});

describe("Detail views", () => {
  it("shows only significant ablations, the recheck and the learning curve", () => {
    const p6 = {
      c_ablations: {
        on: "C2",
        heads: {
          category: {
            tags_off: { text: "−0.019 [−0.029, −0.012]†", significant: true },
            len512: { text: "−0.002", significant: false },
          },
          intent: { tags_off: { text: "+0.001", significant: false } },
        },
      },
      input_ablations_B: {
        category: {
          tags_off: { diff: -0.021, ci95: [-0.033, -0.012], significant: true },
          len128: { diff: 0.001, ci95: [-0.01, 0.01], significant: false },
        },
      },
      recheck_agreement: {
        items: 25,
        primary_code: {
          agreement: 0.68,
          agreement_ci95: [0.48, 0.84],
          kappa: 0.55,
          kappa_ci95: [0.28, 0.77],
        },
        g1_vs_not_g1: {
          agreement: 0.84,
          agreement_ci95: [0.68, 0.96],
          kappa: 0.68,
          kappa_ci95: [0.34, 0.92],
        },
      },
      error_codes: {
        rows_coded: 250,
        codes: {
          G1: { meaning: "gold label wrong", total: 124 },
          C2: { meaning: "cut", total: 0 },
        },
      },
      noise: {
        commercial_intent: {
          system: "A",
          g1_rows: 37,
          sample_rows: 50,
          observed_post_accuracy: 0.945,
          adjusted_post_accuracy: 0.989,
        },
      },
    } as unknown as Phase6Detail;
    const curve = {
      system: "C1",
      points: [0.1, 1].map((f) => ({ train_fraction: f, mean_primary: 0.6 + f / 10, heads: {} })),
    };
    render(<AblationsView p6={p6} curve={curve} />);
    expect(screen.getByText("−0.019 [−0.029, −0.012]†")).toBeInTheDocument();
    expect(screen.queryByText("intent")).not.toBeInTheDocument();
    expect(screen.queryByText("len 128")).not.toBeInTheDocument();
    expect(screen.getByText("G1: gold label wrong")).toBeInTheDocument();
    expect(screen.queryByText("C2: cut")).not.toBeInTheDocument();
    expect(screen.getByText(/68% \[0\.480, 0\.840\]/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Learning curve (validation)" })).toBeInTheDocument();
  });

  it("shows AP vs k and the balanced head-update F1", () => {
    const pt = (ap: number, f1: number) => ({
      ap: { mean: ap, sd: 0 },
      f1: { mean: f1, sd: 0 },
      old_macro: { mean: 0.65, sd: 0 },
    });
    const ks = ["5", "10", "20", "50", "100"];
    const p8 = {
      fewshot: {
        C: {
          subcategory: {
            label: "food_and_cooking__restaurants_and_eating_out",
            validation_positives: 266,
            full_retrain_upper_bound: { ap: 0.94, f1: 0.86 },
            methods: {
              head_update: Object.fromEntries(ks.map((k) => [k, pt(0.8, 0.13)])),
              zero_shot: { "0": pt(0.15, 0) },
            },
          },
        },
      },
      balanced_head_update: {
        C: { head_update_balanced: Object.fromEntries(ks.map((k) => [k, pt(0.8, 0.53)])) },
      },
      discovery_simulated: {
        subject_tags: {
          label: "street_food",
          clusters: 24,
          best_cluster: { purity: 1, recall: 0.5, size: 33 },
        },
      },
      discovery_real_clusters: 30,
    } as unknown as Phase8Detail;
    render(<ExtensibilityView p8={p8} />);
    expect(screen.getAllByText("0.530").length).toBe(5);
    expect(screen.getByText("0.940")).toBeInTheDocument();
    expect(screen.getByText(/30 clusters/)).toBeInTheDocument();
  });

  it("shows C1's size and the pipeline throughput", () => {
    render(
      <CostView
        cost={{
          c1: {
            parameters_total_m: 118.3,
            parameters_trained_m: 0.67,
            adapter_mb_fp16: 1.34,
            gpu_l4_posts_per_s: 1724,
            cpu_6_threads_forward_posts_per_s: 48.9,
          },
          pipeline_cpu_6_threads: {
            used: { A_posts_per_s: 115.2, B_posts_per_s: 22.4, C1_posts_per_s: 13.2 },
            length_sorted_supplementary_D168: {
              A_posts_per_s: 100.5,
              B_posts_per_s: 20,
              C1_posts_per_s: 19.2,
            },
            cpu_model: "test cpu",
            posts_timed: 512,
          },
        }}
      />,
    );
    const table = screen.getByRole("table");
    expect(within(table).getByText("13.2 posts/s")).toBeInTheDocument();
    expect(screen.getByText("1724 posts/s")).toBeInTheDocument();
  });
});
