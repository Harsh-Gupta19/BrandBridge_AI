export type TaxonomyKind =
  | "category"
  | "subcategory"
  | "subject_tag"
  | "editorial_format"
  | "intent"
  | "commercial_intent"
  | "language";

export interface TaxonomyTerm {
  kind: TaxonomyKind;
  term_id: string;
  parent_id: string | null;
  name: string;
  definition: string | null;
  iso_codes: string[];
  selectable: boolean;
  sort_order: number;
}

/** An older stored category word and the term it now means. */
export interface LegacyCategory {
  legacy_value: string;
  category_id: string | null;
  subcategory_id: string | null;
  /** Ambiguous (e.g. "entertainment"): the user picks one of `options`. */
  needs_confirmation: boolean;
  options: string[];
  /** A word that may no longer be saved (pets, sports): the terms to offer instead. */
  write_options?: string[];
}

export interface Taxonomy {
  taxonomy_version: string;
  terms: TaxonomyTerm[];
  legacy_categories?: LegacyCategory[];
}

/** kind -> term id -> display name. */
export type TaxonomyNames = Partial<Record<TaxonomyKind, Record<string, string>>>;

export function taxonomyNames(taxonomy: Taxonomy | undefined | null): TaxonomyNames {
  const names: TaxonomyNames = {};
  for (const term of taxonomy?.terms ?? []) {
    (names[term.kind] ??= {})[term.term_id] = term.name;
  }
  return names;
}
