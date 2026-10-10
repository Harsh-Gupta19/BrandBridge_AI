import { describe, expect, it } from "vitest";

import { mergeClassProp } from "@/utils/mergeClassProp";

describe("mergeClassProp", () => {
  it("joins classes and skips falsy values", () => {
    const failed = false;
    expect(mergeClassProp("hint", "saveNote", failed && "saveNoteError", null, undefined)).toBe(
      "hint saveNote",
    );
  });

  it("flattens arrays and reads condition maps", () => {
    expect(mergeClassProp(["step", ["stepNext"]], { stepDone: true, stepOff: false })).toBe(
      "step stepNext stepDone",
    );
  });

  it("returns an empty string when nothing applies", () => {
    expect(mergeClassProp(false, "", null)).toBe("");
  });
});
