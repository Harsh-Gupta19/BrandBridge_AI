import type { ContentEdits } from "@/types/creatorAnalysis";

export const NO_EDITS: ContentEdits = { added_categories: [], removed_categories: [] };
// The model's "can't tell" bucket is not a category a creator can add.
export const NOT_PICKABLE = new Set(["unclear"]);

const without = (list: string[], id: string) => list.filter((value) => value !== id);
const withId = (list: string[], id: string) => (list.includes(id) ? list : [...list, id]);

/** The graph edits after adding (or putting back) or removing one category. */
export function editAfter(edits: ContentEdits, action: "add" | "remove", id: string): ContentEdits {
  if (action === "add") {
    // Putting back a category the models found just undoes its removal.
    return edits.removed_categories.includes(id)
      ? { ...edits, removed_categories: without(edits.removed_categories, id) }
      : { ...edits, added_categories: withId(edits.added_categories, id) };
  }
  // Removing a category the creator added just undoes the add.
  return edits.added_categories.includes(id)
    ? { ...edits, added_categories: without(edits.added_categories, id) }
    : { ...edits, removed_categories: withId(edits.removed_categories, id) };
}
