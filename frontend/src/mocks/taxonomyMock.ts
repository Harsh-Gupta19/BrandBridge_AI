import {
  CATEGORY_OPTIONS,
  LEGACY_CATEGORIES,
  TAXONOMY_VERSION,
} from "@/features/taxonomy/taxonomySnapshot";
import type { Taxonomy, TaxonomyTerm } from "@/types/taxonomy";

/** GET /taxonomy for the mock API: the categories and subcategories of the real taxonomy. */
export function taxonomyMock(): Taxonomy {
  const terms: TaxonomyTerm[] = [];
  let subIndex = 0;
  CATEGORY_OPTIONS.forEach((category, index) => {
    terms.push({
      kind: "category",
      term_id: category.value,
      parent_id: null,
      name: category.label,
      definition: null,
      iso_codes: [],
      selectable: true,
      sort_order: index,
    });
    for (const sub of category.subcategories) {
      terms.push({
        kind: "subcategory",
        term_id: sub.value,
        parent_id: category.value,
        name: sub.label,
        definition: null,
        iso_codes: [],
        selectable: true,
        sort_order: subIndex++,
      });
    }
  });
  return { taxonomy_version: TAXONOMY_VERSION, terms, legacy_categories: LEGACY_CATEGORIES };
}
