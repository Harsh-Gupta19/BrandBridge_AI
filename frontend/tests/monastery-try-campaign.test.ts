import fs from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import {
  combine,
  components,
  fsum,
  harmonic,
  hySb,
  noPosts,
  rankHyNp,
  shrink,
  type Components,
  type Evidence,
  type TryPack,
} from "@/features/monastery/data/tryCampaign";

// The HY parity fixture (numbers only, no ids; the same file as on feature/matching-hy) is committed; the
// Try-a-campaign pack is private (never in git), so its tests run only where it exists.
const ROOT = path.resolve(__dirname, "../..");
const FIXTURE = path.join(ROOT, "backend/tests/fixtures/hy_parity_fixture_v1.json");
const PACK = path.join(ROOT, ".local/evidence/matching_v3/monastery/try_pack_v1.json");
const read = <T>(f: string): T | null =>
  fs.existsSync(f) ? (JSON.parse(fs.readFileSync(f, "utf8")) as T) : null;

const WEIGHTS = {
  sub: 0.3,
  best_post: 0.25,
  format: 0.15,
  intent: 0.1,
  commercial: 0.1,
  tags: 0.1,
};
const share = (sums: Record<string, number>, n: number) => ({
  sums,
  total: Object.values(sums).reduce((a, b) => a + b, 0),
  n,
});
const EMPTY = { sums: {}, total: 0, n: 0 };

describe("CA arithmetic (content_alignment.py)", () => {
  it("sums exactly as Python's math.fsum", () => {
    expect(fsum([0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1])).toBe(1);
    expect(fsum([1e100, 1, -1e100])).toBe(1);
    expect(fsum([])).toBe(0);
    expect(fsum([0.3, 0.15, 0.05])).toBe(0.5);
  });

  it("shrinks toward 0.5 with e(n) = min(1, n / 10)", () => {
    expect(shrink(1, 5)).toBeCloseTo(0.75, 15);
    expect(shrink(0.2, 10)).toBe(0.2);
    expect(shrink(0.2, 40)).toBe(0.2);
  });

  it("builds components from evidence and renormalises over the present ones", () => {
    const ev: Evidence = {
      subcategory: share({ a: 3, b: 1 }, 4),
      editorial_formats: share({ tut: 2, vlog: 2 }, 4),
      intent: EMPTY,
      commercial_intent: share({ organic: 1 }, 1),
      subject_tags: { sets: [["t1"], ["t2"], ["t1", "t3"]], n: 3 },
    };
    const req = {
      subcategories: ["a"],
      formats_wanted: ["tut"],
      formats_not_wanted: [],
      intents: ["teach"],
      subject_tags: ["t1"],
      commercial_intents: [],
    };
    const p = components(ev, req, 0.8);
    expect(p.sub).toBeCloseTo(shrink(0.75, 4), 15);
    expect(p.format).toBeCloseTo(shrink(0.5, 4), 15);
    expect(p.intent).toBeNull(); // no evidence
    expect(p.commercial).toBeNull(); // empty field
    expect(p.tags).toBeCloseTo(shrink(2 / 3, 3), 15);
    const present = ["sub", "best_post", "format", "tags"] as const;
    const want =
      present.reduce((s, k) => s + WEIGHTS[k] * (p[k] as number), 0) /
      present.reduce((s, k) => s + WEIGHTS[k], 0);
    expect(combine(p, WEIGHTS)).toBeCloseTo(want, 15);
    const none: Components = {
      sub: null,
      best_post: null,
      format: null,
      intent: null,
      commercial: null,
      tags: null,
    };
    expect(combine(none, WEIGHTS)).toBe(0.5);
    expect(noPosts(none)).toBe(true);
  });
});

interface FixturePair {
  campaign: number;
  objective: string;
  brand_features: Record<string, number>;
  creator_features: Record<string, number>;
  ca_components: Components;
  ca: number;
  no_posts: boolean;
  pool_min_ca_with_posts: number | null;
  expected: {
    b0_sb: number;
    sc: number;
    gate_pass: boolean;
    ca_np: number;
    hy_sb: number;
    hynp_sb: number;
    hynp_sr: number;
    hynp_rank_full_list: number;
    hy_rank_full_list: number;
  };
}
interface Fixture {
  weights: {
    brand: Record<string, Record<string, number>>;
    creator: Record<string, number>;
    gate: number;
    hy: { b0_share: number; ca_share: number };
    ca_components: typeof WEIGHTS;
  };
  pairs: FixturePair[];
}
const fixture = read<Fixture>(FIXTURE);

it("has the committed parity fixture", () => expect(fixture?.pairs.length).toBeGreaterThan(0));

describe("HY parity fixture (backend/tests/fixtures/hy_parity_fixture_v1.json)", () => {
  it("reproduces every pair's CA, no-posts CA, B0 sides, HY / HY-NP Sb and Sr", () => {
    const f = fixture as Fixture;
    const hy = { b0_brand_share: f.weights.hy.b0_share, ca_share: f.weights.hy.ca_share };
    let worst = 0;
    const check = (got: number, want: number) => (worst = Math.max(worst, Math.abs(got - want)));
    for (const p of f.pairs) {
      const w = f.weights.brand[p.objective];
      const wsum = fsum(Object.values(w));
      const b0Sb = fsum(Object.entries(w).map(([k, v]) => v * p.brand_features[k]));
      const sc = fsum(Object.entries(f.weights.creator).map(([k, v]) => v * p.creator_features[k]));
      const ca = combine(p.ca_components, f.weights.ca_components);
      expect(noPosts(p.ca_components)).toBe(p.no_posts);
      const caNp = p.no_posts && p.pool_min_ca_with_posts !== null ? p.pool_min_ca_with_posts : ca;
      check(ca, p.ca);
      check(caNp, p.expected.ca_np);
      check(b0Sb, p.expected.b0_sb);
      check(sc, p.expected.sc);
      expect(sc >= f.weights.gate).toBe(p.expected.gate_pass);
      check(hySb(b0Sb, wsum, ca, hy), p.expected.hy_sb);
      const npSb = hySb(b0Sb, wsum, caNp, hy);
      check(npSb, p.expected.hynp_sb);
      check(harmonic(npSb, sc), p.expected.hynp_sr);
    }
    expect(worst).toBeLessThan(1e-12);
  });

  it("orders each campaign's pairs as the experiment's HY-NP list", () => {
    const f = fixture as Fixture;
    const by = new Map<number, FixturePair[]>();
    for (const p of f.pairs) by.set(p.campaign, [...(by.get(p.campaign) ?? []), p]);
    for (const pairs of by.values()) {
      const got = [...pairs].sort(
        (a, b) =>
          Number(!a.expected.gate_pass) - Number(!b.expected.gate_pass) ||
          b.expected.hynp_sr - a.expected.hynp_sr ||
          a.expected.hy_rank_full_list - b.expected.hy_rank_full_list,
      );
      const want = [...pairs].sort(
        (a, b) => a.expected.hynp_rank_full_list - b.expected.hynp_rank_full_list,
      );
      expect(got).toEqual(want);
    }
  });
});

const pack = read<TryPack>(PACK);

describe.skipIf(!pack)("Try-a-campaign pack (private)", () => {
  it("recomputes every pool creator's CA components from the compact evidence", () => {
    const p = pack as TryPack;
    let worst = 0;
    for (const c of p.campaigns) {
      for (const r of c.pool) {
        const got = components(p.creators[r.creator].evidence, c.requirements, r.best_post);
        for (const k of Object.keys(got) as (keyof Components)[]) {
          expect(got[k] === null).toBe(r.components[k] === null);
          if (got[k] !== null)
            worst = Math.max(worst, Math.abs((got[k] as number) - (r.components[k] as number)));
        }
        worst = Math.max(worst, Math.abs(combine(got, p.weights.ca_components) - r.ca));
      }
    }
    expect(worst).toBeLessThan(1e-12);
  });

  it("reproduces the experiment's HY-NP ranks with the original requirements", () => {
    const p = pack as TryPack;
    for (const c of p.campaigns) {
      const ranked = rankHyNp(p, c, c.requirements);
      expect(ranked.map((s) => s.row.hynp_rank)).toEqual(ranked.map((s) => s.rank));
    }
  });
});
