import { describe, expect, it } from "vitest";

import { getPasswordStrength } from "@/pages/register/passwordStrength";

describe("getPasswordStrength", () => {
  it.each([
    ["abc", "tooShort", 0],
    ["abcdefgh", "weak", 1],
    ["abcdefg1", "fair", 2],
    ["Abcdefg1", "good", 3],
    ["Abcdefg1!", "strong", 4],
  ])("%s -> %s", (password, level, score) => {
    expect(getPasswordStrength(password)).toEqual({ level, score });
  });
});
