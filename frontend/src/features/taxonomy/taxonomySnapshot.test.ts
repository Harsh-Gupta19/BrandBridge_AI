import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  categoryChoices,
  categoryName,
  categoryOf,
  categoryOptions,
  isLegacyCategory,
  toTaxonomyIds,
} from "./categories";
import { CATEGORY_OPTIONS, LEGACY_CATEGORIES, TAXONOMY_VERSION } from "./taxonomySnapshot";

const backend = (file: string) =>
  JSON.parse(readFileSync(resolve(__dirname, "../../../../backend/app/core/taxonomy", file), "utf8"));

describe("taxonomy snapshot", () => {
  it("is the backend taxonomy and crosswalk", () => {
    const taxonomy = backend("brandbridge_taxonomy.json");
    interface Term {
      kind: string;
      id: string;
      name: string;
      parent_id: string | null;
      rules?: { selectable?: boolean };
    }
    const terms: Term[] = taxonomy.terms;
    const selectable = (term: Term) => term.rules?.selectable !== false;
    const categories = terms.filter(
      (term) => term.kind === "category" && selectable(term) && term.id !== "unclear",
    );
    expect(TAXONOMY_VERSION).toBe(taxonomy.taxonomy_version);
    expect(CATEGORY_OPTIONS.map((c) => [c.value, c.label])).toEqual(
      categories.map((c) => [c.id, c.name]),
    );
    for (const category of CATEGORY_OPTIONS) {
      const subs = terms.filter(
        (term) =>
          term.kind === "subcategory" && term.parent_id === category.value && selectable(term),
      );
      expect(category.subcategories.map((s) => [s.value, s.label])).toEqual(
        subs.map((s) => [s.id, s.name]),
      );
    }
    const crosswalk = backend("legacy_crosswalk.json").legacy_to_taxonomy;
    expect(LEGACY_CATEGORIES.map((entry) => entry.legacy_value)).toEqual(Object.keys(crosswalk));
    for (const entry of LEGACY_CATEGORIES) {
      const source = crosswalk[entry.legacy_value];
      expect(entry.needs_confirmation).toBe(Boolean(source.needs_confirmation));
      if (!entry.needs_confirmation) {
        expect([entry.category_id, entry.subcategory_id]).toEqual([
          source.category_id,
          source.subcategory_id,
        ]);
      }
      expect(entry.write_options ?? []).toEqual(source.write_options ?? []);
    }
  });

  it("shows ids and older words by their taxonomy name", () => {
    expect(categoryName("food_and_cooking")).toBe("Food & cooking");
    expect(categoryName("food_and_cooking__recipes")).toBe("Food & cooking / Recipes");
    expect(categoryName("fitness")).toBe("Health & wellness");
    expect(categoryName("gaming")).toBe("Other / Gaming");
    expect(categoryName("knitting")).toBe("knitting");
    expect(categoryOf("food_and_cooking__recipes")).toBe("food_and_cooking");
    expect(categoryOf("travel")).toBe("travel");
    expect(isLegacyCategory("food")).toBe(true);
    expect(isLegacyCategory("food_and_cooking")).toBe(false);
    expect(isLegacyCategory("fashion")).toBe(false);
  });

  it("turns stored words into ids and keeps what it cannot read", () => {
    expect(toTaxonomyIds(["food", "fitness", "yoga", "food_and_cooking"])).toEqual({
      ids: ["food_and_cooking", "health_and_wellness"],
      updated: true,
    });
    expect(toTaxonomyIds(["travel", "food_and_cooking__recipes"])).toEqual({
      ids: ["travel", "food_and_cooking__recipes"],
      updated: false,
    });
    expect(toTaxonomyIds(["entertainment", "knitting"]).ids).toEqual(["entertainment", "knitting"]);
    expect(categoryChoices("entertainment")).toEqual(["music_and_dance", "comedy", "film_and_tv"]);
    expect(categoryChoices("food")).toEqual([]);
    // a word with no term of its own is not converted on save: the page offers these instead
    expect(categoryChoices("sports")).toEqual(["health_and_wellness__fitness_and_workouts"]);
    expect(toTaxonomyIds(["pets"])).toEqual({ ids: ["pets"], updated: false });
    expect(categoryName("pets")).toBe("Other / Other: other");
  });

  it("builds picker options from GET /taxonomy and falls back to the snapshot", () => {
    expect(categoryOptions(undefined)).toBe(CATEGORY_OPTIONS);
    expect(categoryOptions({ taxonomy_version: "x", terms: [] })).toBe(CATEGORY_OPTIONS);
    const term = (kind: "category" | "subcategory", id: string, parent: string | null, order: number, selectable = true) => ({
      kind, term_id: id, parent_id: parent, name: id.toUpperCase(), definition: null, iso_codes: [], selectable, sort_order: order,
    });
    const options = categoryOptions({
      taxonomy_version: "x",
      terms: [
        term("category", "b", null, 1), term("category", "a", null, 0),
        term("category", "unclear", null, 2, false),
        term("subcategory", "a__two", "a", 1), term("subcategory", "a__one", "a", 0),
      ],
    });
    expect(options.map((o) => o.value)).toEqual(["a", "b"]);
    expect(options[0].subcategories.map((s) => s.value)).toEqual(["a__one", "a__two"]);
  });
});
