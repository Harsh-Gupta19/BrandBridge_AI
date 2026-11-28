import type { Example, PackPost } from "./types";

export const SAMPLE_DIMS = [
  "category",
  "subcategory",
  "subject_tags",
  "editorial_format",
  "intent",
  "commercial_intent",
  "language",
] as const;

export interface SampleResult {
  predicted: string[];
  gold: string[];
  right: boolean;
  system: string;
  confidence?: number;
  abstain?: boolean;
  decidedBy?: string;
}

/** One post in the Sample data view: a real validation post (pack) or a synthetic example. */
export interface Sample {
  id: string;
  source: "pack" | "synthetic";
  platform: string;
  provenance: string;
  caption: string;
  results: Partial<Record<string, SampleResult>>;
  pack?: PackPost;
}

const list = (v: string | string[] | undefined) =>
  v === undefined ? [] : Array.isArray(v) ? v : [v];

export function fromPack(posts: PackPost[]): Sample[] {
  return posts.map((p) => ({
    id: p.id,
    source: "pack",
    platform: p.platform.toLowerCase(),
    provenance: p.provenance.toLowerCase(),
    caption: p.caption,
    pack: p,
    results: Object.fromEntries(
      Object.entries(p.results)
        .filter(([, r]) => r)
        .map(([d, r]) => [
          d,
          {
            predicted: list(r!.predicted),
            gold: list(r!.gold),
            right: r!.right,
            system: r!.family,
            confidence: r!.confidence,
            abstain: r!.abstain,
            decidedBy: r!.decided_by,
          },
        ]),
    ),
  }));
}

export function fromSynthetic(examples: Example[]): Sample[] {
  return examples.map((e) => ({
    id: e.ref,
    source: "synthetic",
    platform: e.platform.toLowerCase(),
    provenance: e.provenance.toLowerCase(),
    caption: e.text,
    results: Object.fromEntries(
      Object.entries(e.predicted).map(([d, p]) => [
        d,
        {
          predicted: [p.label],
          gold: list(e.gold[d]),
          right: p.label === e.gold[d],
          system: p.system,
          confidence: p.confidence,
          abstain: p.abstain,
          decidedBy: p.decided_by,
        },
      ]),
    ),
  }));
}

export interface SampleFilter {
  dimension: string; // "all" or a dimension
  label: string; // "all" or a label of that dimension (gold or predicted)
  platform: string; // "all", "instagram", "youtube"
  outcome: "all" | "right" | "wrong";
}

export const NO_FILTER: SampleFilter = {
  dimension: "all",
  label: "all",
  platform: "all",
  outcome: "all",
};

/** Posts matching the filter. With one dimension chosen, label and outcome apply to it alone. */
export function filterSamples(samples: Sample[], f: SampleFilter): Sample[] {
  return samples.filter((s) => {
    if (f.platform !== "all" && s.platform !== f.platform) return false;
    const rs =
      f.dimension === "all"
        ? Object.values(s.results)
        : [s.results[f.dimension]].filter((r) => r !== undefined);
    if (f.dimension !== "all" && rs.length === 0) return false;
    if (
      f.label !== "all" &&
      !rs.some((r) => r!.gold.includes(f.label) || r!.predicted.includes(f.label))
    )
      return false;
    if (f.outcome === "wrong") return rs.some((r) => !r!.right);
    if (f.outcome === "right") return rs.every((r) => r!.right);
    return true;
  });
}

/** Labels seen (gold or predicted) for one dimension, sorted. */
export function labelsOf(samples: Sample[], dimension: string): string[] {
  const out = new Set<string>();
  for (const s of samples) {
    const r = s.results[dimension];
    if (r) for (const l of [...r.gold, ...r.predicted]) out.add(l);
  }
  return [...out].sort();
}

export function wrongCount(s: Sample): number {
  return Object.values(s.results).filter((r) => r && !r.right).length;
}
