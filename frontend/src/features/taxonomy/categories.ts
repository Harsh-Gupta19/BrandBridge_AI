import { useMemo } from "react";

import { useApi } from "@/hooks/useApi";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { LegacyCategory, Taxonomy } from "@/types/taxonomy";

import { CATEGORY_OPTIONS, LEGACY_CATEGORIES, type CategoryOption } from "./taxonomySnapshot";

// One list of categories for creators, campaigns and brands: the shared taxonomy
// (GET /taxonomy). Stored values are taxonomy ids; older rows may still hold words like "food" or
// "fitness", which are shown as the term they now mean.

export type { CategoryOption };

const fold = (value: string) => value.replace(/\s+/g, "").toLowerCase();

interface Index {
  options: CategoryOption[];
  names: Map<string, string>;
  parents: Map<string, string>;
  legacy: Map<string, LegacyCategory>;
}

function buildIndex(options: CategoryOption[], legacy: LegacyCategory[]): Index {
  const names = new Map<string, string>();
  const parents = new Map<string, string>();
  for (const category of options) {
    names.set(category.value, category.label);
    for (const sub of category.subcategories) {
      names.set(sub.value, `${category.label} / ${sub.label}`);
      parents.set(sub.value, category.value);
    }
  }
  return {
    options,
    names,
    parents,
    legacy: new Map(legacy.map((entry) => [fold(entry.legacy_value), entry])),
  };
}

const SNAPSHOT = buildIndex(CATEGORY_OPTIONS, LEGACY_CATEGORIES);

/** The picker options in a GET /taxonomy answer; the built-in copy when it has none. */
export function categoryOptions(taxonomy: Taxonomy | null | undefined): CategoryOption[] {
  const terms = taxonomy?.terms ?? [];
  const categories = terms
    .filter((term) => term.kind === "category" && term.selectable && term.term_id !== "unclear")
    .sort((a, b) => a.sort_order - b.sort_order);
  if (!categories.length) return CATEGORY_OPTIONS;
  return categories.map((category) => ({
    value: category.term_id,
    label: category.name,
    subcategories: terms
      .filter(
        (term) =>
          term.kind === "subcategory" && term.selectable && term.parent_id === category.term_id,
      )
      .sort((a, b) => a.sort_order - b.sort_order)
      .map((term) => ({ value: term.term_id, label: term.name })),
  }));
}

/** The taxonomy id an older stored word now means; null when it is unknown or ambiguous. */
function legacyId(value: string, index: Index = SNAPSHOT): string | null {
  const entry = index.legacy.get(fold(value));
  if (!entry || entry.needs_confirmation || entry.write_options?.length) return null;
  return entry.subcategory_id ?? entry.category_id;
}

/** "Food & cooking", "Food & cooking / Recipes"; an older word shows as its term's name. */
export function categoryName(value: string): string {
  if (SNAPSHOT.names.has(value)) return SNAPSHOT.names.get(value)!;
  const entry = SNAPSHOT.legacy.get(fold(value));
  const id = entry && !entry.needs_confirmation ? (entry.subcategory_id ?? entry.category_id) : null;
  return (id && SNAPSHOT.names.get(id)) || value;
}

/** The category a value sits under (itself for a category id). */
export function categoryOf(value: string): string {
  return SNAPSHOT.parents.get(value) ?? value;
}

/** True when the value is an older word, not a taxonomy id. */
export function isLegacyCategory(value: string): boolean {
  return !SNAPSHOT.names.has(value) && SNAPSHOT.legacy.has(fold(value));
}

/** The options a too-broad older word ("entertainment") must be replaced by; empty otherwise. */
export function categoryChoices(value: string): string[] {
  const entry = SNAPSHOT.names.has(value) ? undefined : SNAPSHOT.legacy.get(fold(value));
  if (!entry) return [];
  // Too broad ("entertainment"), or a word with no term of its own ("sports", "pets").
  return entry.needs_confirmation ? entry.options : (entry.write_options ?? []);
}

/**
 * Stored values as taxonomy ids, in order and without repeats. `updated` is true when an older
 * word was replaced, so the page can say so. Unknown and too-broad words are kept as they are.
 */
export function toTaxonomyIds(values: string[]): { ids: string[]; updated: boolean } {
  const ids: string[] = [];
  let updated = false;
  for (const value of values) {
    const id = SNAPSHOT.names.has(value) ? value : (legacyId(value) ?? value);
    if (id !== value) updated = true;
    if (!ids.includes(id)) ids.push(id);
    else if (id !== value) updated = true;
  }
  return { ids, updated };
}

/** Category picker options from GET /taxonomy (the built-in copy until it answers). */
export function useCategoryOptions(): CategoryOption[] {
  const taxonomy = useApi((signal) => taxonomyService.get(signal), { immediate: true });
  return useMemo(() => categoryOptions(taxonomy.data), [taxonomy.data]);
}
