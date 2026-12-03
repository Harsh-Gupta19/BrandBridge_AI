import { describe, expect, it } from "vitest";
import { z } from "zod";

import { cleanEmail } from "./cleanEmail";

describe("cleanEmail", () => {
  it("removes invisible characters that make a valid address fail", () => {
    const pasted = "\u200Btrisha.rao@example\u2060.com\u200B";
    expect(z.string().email().safeParse(pasted).success).toBe(false);
    expect(cleanEmail(pasted)).toBe("trisha.rao@example.com");
  });

  it("leaves what a person can see as it is", () => {
    expect(cleanEmail("a.b+c_d-e@mail.example.co.in")).toBe("a.b+c_d-e@mail.example.co.in");
    expect(cleanEmail("not an email")).toBe("not an email");
  });
});
