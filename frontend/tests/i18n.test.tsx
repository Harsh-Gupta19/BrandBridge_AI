import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Trans, trans } from "@/i18n";
import { interpolate } from "@/i18n/translate";

describe("trans", () => {
  it("returns the English text for a key", () => {
    expect(trans("auth.login.title")).toBe("Welcome back");
  });

  it("fills $placeholders", () => {
    expect(trans("auth.validation.passwordTooShort", { min: 8 })).toBe("Use at least 8 characters");
    expect(trans("pages.campaignDetail.title", { id: "42" })).toBe("Campaign 42");
  });

  it("keeps the inner text of tags when rendering plain text", () => {
    expect(trans("auth.login.noAccount")).toBe("New to BrandBridge? Create an account");
  });

  it("leaves unknown $placeholders visible", () => {
    expect(interpolate("Hi, I am $user", {})).toBe("Hi, I am $user");
  });

  it("returns the key itself when it is missing", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    // @ts-expect-error -- deliberately unknown key
    expect(trans("auth.nope")).toBe("auth.nope");
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });
});

describe("<Trans>", () => {
  it("renders tags through the given renderer", () => {
    render(
      <p data-testid="out">
        <Trans
          k="auth.login.noAccount"
          values={{ link: (text) => <a href="/register">{text}</a> }}
        />
      </p>,
    );
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute(
      "href",
      "/register",
    );
    expect(screen.getByTestId("out")).toHaveTextContent("New to BrandBridge? Create an account");
  });
});
