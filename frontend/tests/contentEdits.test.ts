import { describe, expect, it } from "vitest";

import { editAfter, NO_EDITS } from "@/pages/dashboard/creator-setup/profile/contentEdits";

describe("content edits", () => {
  it("adds and removes categories, undoing the opposite edit first", () => {
    const added = editAfter(NO_EDITS, "add", "travel");
    expect(added.added_categories).toEqual(["travel"]);
    // removing a category the creator added just undoes the add
    expect(editAfter(added, "remove", "travel")).toEqual(NO_EDITS);
    const removed = editAfter(NO_EDITS, "remove", "food");
    expect(removed.removed_categories).toEqual(["food"]);
    // adding a removed category back just undoes the removal
    expect(editAfter(removed, "add", "food")).toEqual(NO_EDITS);
  });

  it("never lists the same category twice", () => {
    const once = editAfter(NO_EDITS, "remove", "food");
    expect(editAfter(once, "remove", "food").removed_categories).toEqual(["food"]);
  });
});
