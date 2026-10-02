import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/i18n/en", () => ({
  en: {
    greeting: {
      dollar: "Hi, I am $user",
      tag: "Hi, I am <user></user>",
      selfClosing: "Hi, I am <user/>!",
    },
  },
}));

const { trans } = await import("@/i18n/translate");
const { Trans } = await import("@/i18n/Trans");

// The keys only exist in the mocked dictionary above.
type AnyKey = Parameters<typeof trans>[0];

describe("dynamic values", () => {
  it("supports $user, <user></user> and <user/> in plain text", () => {
    expect(trans("greeting.dollar" as AnyKey, { user: "Priya" })).toBe("Hi, I am Priya");
    expect(trans("greeting.tag" as AnyKey, { user: "Priya" })).toBe("Hi, I am Priya");
    expect(trans("greeting.selfClosing" as AnyKey, { user: "Priya" })).toBe("Hi, I am Priya!");
  });

  it("renders a React node in place of a tag", () => {
    render(
      <p data-testid="out">
        <Trans k={"greeting.tag" as AnyKey} values={{ user: <strong>Priya</strong> }} />
      </p>,
    );
    expect(screen.getByText("Priya").tagName).toBe("STRONG");
    expect(screen.getByTestId("out")).toHaveTextContent("Hi, I am Priya");
  });
});
