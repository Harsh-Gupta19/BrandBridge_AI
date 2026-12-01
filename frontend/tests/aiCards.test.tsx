import { render, screen } from "@testing-library/react";
import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BriefInShort } from "@/features/ai/BriefInShort";
import { isAiChainsEnabled } from "@/features/ai/flags";
import { InASentence, NumberCheckNote } from "@/features/ai/InASentence";
import { aiService } from "@/services/Ai/aiService";
import type { BriefSummary, MatchExplanation } from "@/services/Ai/types";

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
    expect(screen.getByText("The short answer")).toBeInTheDocument();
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

describe("B12 for the creator", () => {
  it("titles the sentence for the creator", async () => {
    vi.spyOn(aiService, "explanation").mockResolvedValue(response(sentence()));
    render(<InASentence campaignId="c1" creatorId="k1" reader="creator" />);
    expect(await screen.findByText("Why this suits you")).toBeInTheDocument();
  });

  const brief = (overrides: Partial<BriefSummary> = {}): BriefSummary => ({
    points: ["Make 3 reels about millet snacks.", "Keep competitor brands out of frame."],
    numbers_checked: 1,
    source: "ai",
    note: null,
    prompt_version: "brief_summary_v1",
    cache_hit: false,
    run_id: "r2",
    ...overrides,
  });

  it("shows the brief in short as AI points", async () => {
    const spy = vi.spyOn(aiService, "briefSummary").mockResolvedValue(response(brief()));
    render(<BriefInShort campaignId="c1" creatorId="k1" />);
    expect(await screen.findByText("Make 3 reels about millet snacks.")).toBeInTheDocument();
    expect(screen.getByText("The brief in short")).toBeInTheDocument();
    expect(screen.getByText("AI-generated")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledWith(expect.anything(), "c1", "k1");
  });

  it("hides the brief in short unless the AI wrote it", async () => {
    vi.spyOn(aiService, "briefSummary").mockResolvedValue(
      response(brief({ source: "template", points: [], note: "Written from the brief." })),
    );
    const { container } = render(<BriefInShort campaignId="c1" creatorId="k1" />);
    await vi.waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("hides the brief in short when the call fails", async () => {
    vi.spyOn(aiService, "briefSummary").mockRejectedValue(new AxiosError("failed", "ERR_NETWORK"));
    const { container } = render(<BriefInShort campaignId="c1" creatorId="k1" />);
    await vi.waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
