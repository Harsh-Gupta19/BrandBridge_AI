// "Try a campaign" (design brief §5, option B; dev only). Content alignment (CA) and the HY + no-posts
// (HY-NP) ranking in the browser, matching the Matching v3 experiment exactly:
//   backend/app/ml/training/matching_v3/content_alignment.py (components, combine),
//   matching_v2/signals.py (shrink), matching_v3/p7.py (np_ca), matching_v3/p45.py (gold_order, harmonic).
// The pack is private (real names and captions): git-ignored, served by the dev server only.

export const COMPONENTS = ["sub", "best_post", "format", "intent", "commercial", "tags"] as const;
export type Component = (typeof COMPONENTS)[number];
export type Components = Record<Component, number | null>;

export const EDITABLE = [
  "subcategories",
  "formats_wanted",
  "intents",
  "subject_tags",
  "commercial_intents",
] as const;
export type EditableField = (typeof EDITABLE)[number];
export type Requirements = Record<EditableField | "formats_not_wanted", string[]>;

export interface ShareEvidence {
  sums: Record<string, number>; // value → summed confidence of the posts counting in the dimension
  total: number; // summed confidence of all counting posts
  n: number; // posts counting in the dimension
}
export interface Evidence {
  subcategory: ShareEvidence;
  editorial_formats: ShareEvidence;
  intent: ShareEvidence;
  commercial_intent: ShareEvidence;
  subject_tags: { sets: string[][]; n: number };
}

export type Ratings = Record<"content_fit" | "brand_overall" | "creator_accept", number>;

export interface PoolRow {
  creator: string;
  hy_rank: number;
  hynp_rank: number;
  b0_rank: number;
  cf2_rank: number | null;
  hy_sb: number;
  b0_sb: number;
  sc: number;
  gate: boolean;
  cf2: { sb: number; sc: number; gate: boolean } | null;
  ca: number;
  components: Components;
  best_post: number | null;
  no_posts: boolean;
  ratings: Partial<Record<"A" | "B", Ratings>>;
}

/** The campaign as the judges' full card showed it (P3-A), parsed by the pack generator. */
export interface CampaignHeader {
  title: string;
  facts: Record<string, string>; // brand, vertical, objective, platforms, content, categories, languages, …
  constraints: string | null;
  brief: string;
  deliverables: string | null; // the brief's "Platforms and deliverables" line, when it has one
  requirements_box: { label: string; text: string; field: string | null }[];
  offered: number | null; // the offer per creator the budget filter used
}

export interface TryCampaign {
  header?: CampaignHeader; // packs built before the header was added have none
  key: string;
  in_viewer: boolean;
  category: string;
  objective: string;
  gold: boolean;
  requirements: Requirements;
  pool: PoolRow[]; // in HY order (the full eligible list, normal condition)
}

export interface TaxonomyOption {
  id: string;
  name: string;
  parent: string | null;
}

export interface TryPack {
  private: true;
  kind: string;
  generated_at: string;
  weights: {
    ca_components: Record<Component, number>;
    hy: { b0_brand_share: number; ca_share: number };
    gate: number;
    neutral_ca: number;
  };
  taxonomy: Record<
    "subcategories" | "formats" | "intents" | "subject_tags" | "commercial_intents",
    TaxonomyOption[]
  >;
  creators: Record<string, { name: string; captions: string[]; evidence: Evidence }>;
  card_words?: Record<string, string>; // each editable value as the requirements box words it
  campaigns: TryCampaign[];
}

// ---- The experiment's arithmetic ----

/**
 * Python's math.fsum: an exactly rounded sum (Shewchuk's partials with Python's final rounding step). The
 * experiment sums with fsum, and a plain sum can land one ulp off (0.49999999999999994 instead of 0.5), which
 * flips a creator gate at 0.5.
 */
export function fsum(values: Iterable<number>): number {
  const partials: number[] = [];
  for (let x of values) {
    let i = 0;
    for (let y of partials) {
      if (Math.abs(x) < Math.abs(y)) [x, y] = [y, x];
      const hi = x + y;
      const lo = y - (hi - x);
      if (lo) partials[i++] = lo;
      x = hi;
    }
    partials.length = i;
    partials.push(x);
  }
  let n = partials.length;
  if (!n) return 0;
  let hi = partials[--n];
  let lo = 0;
  while (n > 0) {
    const x = hi;
    const y = partials[--n];
    hi = x + y;
    lo = y - (hi - x);
    if (lo) break;
  }
  if (n > 0 && ((lo < 0 && partials[n - 1] < 0) || (lo > 0 && partials[n - 1] > 0))) {
    const y = lo * 2;
    const x = hi + y;
    if (y === x - hi) hi = x;
  }
  return hi;
}

const NEUTRAL = 0.5;
const EVIDENCE_POSTS = 10;

/** e(n) = min(1, n / 10); shrink(x) = e·x + (1 − e)·0.5 (matching_v2 signals.shrink). */
export function shrink(raw: number, n: number): number {
  const e = Math.min(1, n / EVIDENCE_POSTS);
  return e * raw + (1 - e) * NEUTRAL;
}

function share(d: ShareEvidence, wanted: readonly string[]): number {
  const keep = new Set(wanted);
  return fsum(Object.entries(d.sums).flatMap(([v, q]) => (keep.has(v) ? [q] : []))) / d.total;
}

/** The six components of one pair; null = left out (empty campaign field, or no evidence). */
export function components(ev: Evidence, req: Requirements, bestPost: number | null): Components {
  const shareComp = (d: ShareEvidence, wanted: string[]) =>
    wanted.length && d.n ? shrink(share(d, wanted), d.n) : null;
  const fmt = ev.editorial_formats;
  const wanted = req.formats_wanted;
  const notWanted = req.formats_not_wanted;
  const format =
    (wanted.length || notWanted.length) && fmt.n
      ? shrink(Math.min(1, Math.max(0, share(fmt, wanted) - share(fmt, notWanted))), fmt.n)
      : null;
  const tagWanted = new Set(req.subject_tags);
  const tags =
    tagWanted.size && ev.subject_tags.n
      ? shrink(
          ev.subject_tags.sets.filter((s) => s.some((t) => tagWanted.has(t))).length /
            ev.subject_tags.n,
          ev.subject_tags.n,
        )
      : null;
  return {
    sub: shareComp(ev.subcategory, req.subcategories),
    best_post: bestPost,
    format,
    intent: shareComp(ev.intent, req.intents),
    commercial: shareComp(ev.commercial_intent, req.commercial_intents),
    tags,
  };
}

/** CA = Σ w·c / Σ w over the present components; 0.5 when none is present. */
export function combine(parts: Components, weights: Record<Component, number>): number {
  const present = COMPONENTS.filter((k) => parts[k] !== null && parts[k] !== undefined);
  if (!present.length) return NEUTRAL;
  return (
    fsum(present.map((k) => weights[k] * (parts[k] as number))) /
    fsum(present.map((k) => weights[k]))
  );
}

export function noPosts(parts: Components): boolean {
  return COMPONENTS.every((k) => parts[k] === null || parts[k] === undefined);
}

/** Sr as production combines the two sides (scoring-v2 `combine: harmonic`). */
export function harmonic(sb: number, sc: number): number {
  return sb <= 0 || sc <= 0 ? 0 : (2 * sb * sc) / (sb + sc);
}

/** HY's brand side: share × B0's Sb (its weights rescaled to sum 1) + share × CA. */
export function hySb(
  b0Sb: number,
  weightSum: number,
  ca: number,
  hy: { b0_brand_share: number; ca_share: number },
) {
  return (hy.b0_brand_share * b0Sb) / weightSum + hy.ca_share * ca;
}

// ---- One campaign, ranked live ----

export interface Scored {
  row: PoolRow;
  name: string;
  parts: Components;
  ca: number; // CA from the requirements in force
  caUsed: number; // CA after the no-posts rule
  noPosts: boolean;
  sb: number;
  sr: number;
  rank: number;
}

/**
 * HY-NP for the given requirements: CA recomputed from each creator's evidence (best_post fixed); a creator with no
 * component present gets the pool's lowest CA among creators with posts (p7.np_ca); Sb = HY's Sb + 0.35·(CA used −
 * the experiment's CA); ordered gate pass first, Sr high first, ties in HY's order (p45.gold_order).
 */
export function rankHyNp(pack: TryPack, campaign: TryCampaign, req: Requirements): Scored[] {
  const w = pack.weights;
  const rows = campaign.pool.map((row) => {
    const c = pack.creators[row.creator];
    const parts = components(c.evidence, req, row.best_post);
    return { row, name: c.name, parts, ca: combine(parts, w.ca_components), np: noPosts(parts) };
  });
  const withPosts = rows.filter((r) => !r.np).map((r) => r.ca);
  const low = withPosts.length ? Math.min(...withPosts) : null;
  const scored = rows.map((r, i) => {
    const caUsed = r.np && low !== null ? low : r.ca;
    const delta = caUsed - r.row.ca;
    // Unchanged CA keeps HY's own Sb exactly (as gold_order leaves non-replaced creators untouched).
    const sb = Math.abs(delta) < 1e-12 ? r.row.hy_sb : r.row.hy_sb + w.hy.ca_share * delta;
    return { ...r, i, caUsed, sb, sr: harmonic(sb, r.row.sc) };
  });
  scored.sort((a, b) => Number(!a.row.gate) - Number(!b.row.gate) || b.sr - a.sr || a.i - b.i);
  return scored.map((s, n) => ({
    row: s.row,
    name: s.name,
    parts: s.parts,
    ca: s.ca,
    caUsed: s.caUsed,
    noPosts: s.np,
    sb: s.sb,
    sr: s.sr,
    rank: n + 1,
  }));
}

export interface Move {
  scored: Scored;
  before: number; // rank with the original requirements
  beforeCa: number;
  beforeParts: Components;
}

/** Creators entering, leaving or moving within the top k after an edit. */
export function moves(original: Scored[], edited: Scored[], k = 10) {
  const was = new Map(original.map((s) => [s.row.creator, s]));
  const now = new Map(edited.map((s) => [s.row.creator, s]));
  const pick = (s: Scored, other: Map<string, Scored>): Move => {
    const o = other.get(s.row.creator) ?? s;
    return { scored: s, before: o.rank, beforeCa: o.caUsed, beforeParts: o.parts };
  };
  const entered = edited.slice(0, k).filter((s) => (was.get(s.row.creator)?.rank ?? 0) > k);
  const left = original
    .slice(0, k)
    .filter((s) => (now.get(s.row.creator)?.rank ?? 0) > k)
    .map((s) => now.get(s.row.creator) ?? s);
  return {
    entered: entered.map((s) => pick(s, was)),
    left: left.map((s) => pick(s, was)),
  };
}

export function sameRequirements(a: Requirements, b: Requirements) {
  return (Object.keys(a) as (keyof Requirements)[]).every(
    (k) => a[k].length === b[k].length && a[k].every((v, i) => v === b[k][i]),
  );
}

// ---- Loading (dev server only) ----

/** Same path as the dev-only route in vite.monastery.config.ts. */
export const TRY_PACK_ROUTE = "/__monastery_private/try_pack_v1.json";
export const TRY_PACK_COMMAND = "cd backend && PYTHONPATH=. python scripts/monastery_try_pack.py";

export async function loadTryPack(signal?: AbortSignal): Promise<TryPack | null> {
  if (!import.meta.env.DEV || typeof fetch === "undefined") return null;
  try {
    const res = await fetch(TRY_PACK_ROUTE, { signal, cache: "no-store" });
    if (!res.ok) return null;
    const pack = (await res.json()) as TryPack;
    return pack?.private === true && pack.kind === "monastery_try_pack_v1" ? pack : null;
  } catch {
    return null;
  }
}
