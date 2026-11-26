import { render, screen } from "@testing-library/react";
import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { afterEach, describe, expect, it, vi } from "vitest";

import { isAiChainsEnabled } from "@/features/ai/flags";
import { InASentence, NumberCheckNote } from "@/features/ai/InASentence";
import { aiService } from "@/services/Ai/aiService";
import type { MatchExplanation } from "@/services/Ai/types";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

const sentence = (overrides: Partial<MatchExplanation> = {}): MatchExplanation => ({
  summary: "A strong fit: 4.7 % engagement and an ask of ₹18,000. One flag: a partnership 67 days ago.",
  numbers_checked: 3,
  source: "ai",
  note: null,
  prompt_version: "explain_match_v1",
  cache_hit: false,
  run_id: "r1",
  ...overrides,
});

afterEach(() => vi.restoreAllMocks());

describe("E02 In a sentence (screens v8)", () => {
  it("is off unless VITE_AI_CHAINS_ENABLED is true", () => {
    expect(isAiChainsEnabled()).toBe(false);
  });

  it("shows the AI sentence with its numbers highlighted and counted", async () => {
    const spy = vi.spyOn(aiService, "explanation").mockResolvedValue(response(sentence()));
    render(<InASentence campaignId="c1" creatorId="k1" />);
    expect(await screen.findByText("3 numbers checked")).toBeInTheDocument();
    expect(screen.getByText("In a sentence")).toBeInTheDocument();
    expect(screen.getByText("AI-generated")).toBeInTheDocument();
    expect(screen.getByText("4.7 %").tagName).toBe("MARK");
    expect(screen.getByText("₹18,000").tagName).toBe("MARK");
    expect(spy).toHaveBeenCalledWith(expect.anything(), "c1", "k1");
  });

  it("shows nothing when the sentence was not written by the AI (evidence-only fallback)", async () => {
    vi.spyOn(aiService, "explanation").mockResolvedValue(
      response(sentence({ source: "template", numbers_checked: 0, note: "Written from the match data." })),
    );
    const { container } = render(<InASentence campaignId="c1" creatorId="k1" />);
    await vi.waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("shows nothing when the call fails", async () => {
    vi.spyOn(aiService, "explanation").mockRejectedValue(new AxiosError("failed", "ERR_NETWORK"));
    const { container } = render(<InASentence campaignId="c1" creatorId="k1" />);
    await vi.waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("explains what happens when a number does not check out", () => {
    render(<NumberCheckNote />);
    expect(screen.getByText("If a number does not check out")).toBeInTheDocument();
    expect(screen.getByText(/never a sentence with a wrong number/)).toBeInTheDocument();
  });
});
