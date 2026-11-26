import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BriefReadingCard } from "@/features/ai/BriefReadingCard";
import { isAiChainsEnabled } from "@/features/ai/flags";
import { ProposalDraftCard } from "@/features/ai/ProposalDraftCard";
import { WhyThisMatch } from "@/features/ai/WhyThisMatch";
import { aiService } from "@/services/Ai/aiService";
import type { BriefDraft, MatchExplanation, ProposalDraft } from "@/services/Ai/types";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

const explanation = (overrides: Partial<MatchExplanation> = {}): MatchExplanation => ({
  summary: "A 72 % match: the ask fits the budget.",
  strengths: ["Budget fit: 90 %"],
  watch_outs: ["Available from 5 January"],
  source: "ai",
  note: null,
  prompt_version: "explain_match_v1",
  cache_hit: false,
  run_id: "r1",
  ...overrides,
});

const draft = (overrides: Partial<ProposalDraft> = {}): ProposalDraft => ({
  sender: "brand",
  subject: "Join our Millet Snack Launch",
  message: "Hi Kabita, we'd love 3 reels.",
  source: "ai",
  note: null,
  prompt_version: "proposal_draft_v1",
  guideline_sources: ["Brand guidelines, p. 4"],
  sent: false,
  run_id: "r2",
  ...overrides,
});

afterEach(() => vi.restoreAllMocks());

describe("AI cards", () => {
  it("are off unless VITE_AI_CHAINS_ENABLED is true", () => {
    expect(isAiChainsEnabled()).toBe(false);
  });

  it("shows the explanation with its strengths and checks", async () => {
    const spy = vi.spyOn(aiService, "explanation").mockResolvedValue(response(explanation()));
    render(<WhyThisMatch campaignId="c1" creatorId="k1" />);
    expect(await screen.findByText("A 72 % match: the ask fits the budget.")).toBeInTheDocument();
    expect(screen.getByText("Budget fit: 90 %")).toBeInTheDocument();
    expect(screen.getByText("Available from 5 January")).toBeInTheDocument();
    expect(screen.getByText(/Written by AI/)).toBeInTheDocument();
    expect(spy).toHaveBeenCalledWith(expect.anything(), "c1", "k1");
  });

  it("shows the template note when the AI did not write it", async () => {
    vi.spyOn(aiService, "explanation").mockResolvedValue(
      response(
        explanation({ source: "template", note: "Written from the match data. The AI assistant isn't set up." }),
      ),
    );
    render(<WhyThisMatch campaignId="c1" creatorId="k1" />);
    expect(await screen.findByText(/isn't set up/)).toBeInTheDocument();
    expect(screen.queryByText(/Written by AI/)).not.toBeInTheDocument();
  });

  it("offers a retry when the explanation fails", async () => {
    vi.spyOn(aiService, "explanation").mockRejectedValue(new AxiosError("failed", "ERR_NETWORK"));
    render(<WhyThisMatch campaignId="c1" creatorId="k1" />);
    expect(await screen.findByText("The explanation couldn't be loaded.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("drafts an editable invitation for the brand that is not sent", async () => {
    const spy = vi.spyOn(aiService, "proposalDraft").mockResolvedValue(response(draft()));
    render(<ProposalDraftCard campaignId="c1" creatorId="k1" sender="brand" />);
    expect(screen.getByText("Invitation draft")).toBeInTheDocument();
    expect(screen.getByText(/Nothing is saved or sent/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Write a draft" }));
    await waitFor(() => expect(screen.getByLabelText("Subject")).toHaveValue("Join our Millet Snack Launch"));
    expect(spy).toHaveBeenCalledWith(expect.anything(), "c1", "k1");
    expect(screen.getByText("Drew on: Brand guidelines, p. 4")).toBeInTheDocument();
    const message = screen.getByLabelText("Message");
    await userEvent.type(message, " Thanks!");
    expect(message).toHaveValue("Hi Kabita, we'd love 3 reels. Thanks!");
    expect(screen.getByRole("button", { name: "Draft again" })).toBeInTheDocument();
  });

  it("titles the creator's draft as a proposal to the brand", () => {
    render(<ProposalDraftCard campaignId="c1" creatorId="k1" sender="creator" />);
    expect(screen.getByText("Proposal draft")).toBeInTheDocument();
    expect(screen.getByText(/proposal to this brand/)).toBeInTheDocument();
  });

  it("lists only brief suggestions that differ from the form and applies them", async () => {
    const reading: BriefDraft = {
      campaign_id: "c1",
      parser_version: "campaign_parser_v1",
      requires_confirmation: true,
      suggestions: [
        { field: "budget_max", value: 150000, confidence: 0.95, sure: true, quote: "Budget is 1,50,000" },
        { field: "min_followers", value: 10000, confidence: 0.6, sure: false, quote: null },
        { field: "platforms", value: ["INSTAGRAM"], confidence: 0.9, sure: true, quote: null },
      ],
      target_audience: "young parents in Pune",
      key_messages: ["no added sugar"],
      unmapped_text: [],
      ai_used: true,
      note: null,
      run_id: "r3",
    };
    vi.spyOn(aiService, "parseBrief").mockResolvedValue(response(reading));
    const onApply = vi.fn();
    render(
      <BriefReadingCard
        campaignId="c1"
        current={{ budget_max: "", min_followers: "", platforms: ["INSTAGRAM"] }}
        onApply={onApply}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Read the brief with AI" }));
    expect(await screen.findByText("1,50,000")).toBeInTheDocument();
    expect(screen.getByText("From “Budget is 1,50,000”")).toBeInTheDocument();
    expect(screen.getByText("Please check")).toBeInTheDocument();
    expect(screen.queryByText("Platforms")).not.toBeInTheDocument(); // already on the page
    expect(screen.getByText("1 more match what is already on this page.")).toBeInTheDocument();
    expect(screen.getByText(/young parents in Pune/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use all sure ones" }));
    expect(onApply).toHaveBeenCalledWith("budget_max", 150000);
    expect(onApply).not.toHaveBeenCalledWith("min_followers", 10000);
  });
});
