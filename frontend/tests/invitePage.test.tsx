import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { InvitePage } from "@/pages/dashboard/matching/InvitePage";
import { aiService } from "@/services/Ai/aiService";
import type { CampaignMatchRun, ProposalDraft } from "@/services/Ai/types";
import { workflowService } from "@/services/Ai/workflowService";
import { proposalService } from "@/services/Proposals/proposalService";
import type { InviteCreator, InvitePage as InvitePageData } from "@/services/Proposals/types";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

function conflict(detail: string) {
  const error = new AxiosError("failed", "ERR_BAD_REQUEST");
  error.response = { data: { detail }, status: 409, statusText: "Conflict", headers: {}, config: { headers: new AxiosHeaders() } };
  return error;
}

const creator = (overrides: Partial<InviteCreator> = {}): InviteCreator => ({
  creator_id: "k1",
  display_name: "Meera Iyer",
  rank: 1,
  reciprocal_score: 0.84,
  match_score_id: "m1",
  card_total: 11000,
  template_message: "Hi Meera Iyer, template.",
  open_proposal: false,
  draft_proposal_id: null,
  draft_amount: null,
  draft_message: null,
  draft_ai_assisted: false,
  ...overrides,
});

const pageData = (overrides: Partial<InvitePageData> = {}): InvitePageData => ({
  campaign_id: "c1",
  title: "Millet Munchies — Diwali",
  published: true,
  deliverables: [
    { content_type: "INSTAGRAM_REEL", count: 1 },
    { content_type: "INSTAGRAM_STORY", count: 2 },
  ],
  starts_on: "2026-10-12",
  ends_on: "2026-10-26",
  cap: 18000,
  budget_max: 300000,
  creators: [
    creator(),
    creator({ creator_id: "k2", display_name: "Priya Nair", rank: 2, reciprocal_score: 0.78, card_total: 18000, template_message: "Hi Priya Nair, template." }),
  ],
  unknown_creator_ids: [],
  ...overrides,
});

const aiDraft = (message: string): ProposalDraft => ({
  sender: "brand", subject: "Invite", message, source: "ai", note: null,
  prompt_version: "proposal_draft_v1", guideline_sources: [], sent: false, run_id: "run-1",
});

function open(path = "/c/c1/invite?creators=k1,k2") {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/c/:id/invite" element={<InvitePage />} />
        <Route path="/dashboard/proposals" element={<p>E06 proposals inbox</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  window.localStorage.clear();
});

const run = (state: CampaignMatchRun["state"]): CampaignMatchRun => ({
  run_id: "run-g", campaign_id: "c1", state, drafts: [], errors: [],
});

describe("E05 with the LangGraph flow (F12): same screen, drafts from one graph run", () => {
  it("starts on the shortlist, approves at the interrupt, then shows the saved AI drafts", async () => {
    vi.stubEnv("VITE_AI_CHAINS_ENABLED", "true");
    vi.stubEnv("VITE_AI_WORKFLOW_ENABLED", "true");
    const saved = pageData({
      creators: [
        creator({ draft_proposal_id: "p1", draft_message: "Graph draft for Meera", draft_ai_assisted: true }),
        creator({ creator_id: "k2", display_name: "Priya Nair", draft_proposal_id: "p2", draft_message: "Graph draft for Priya", draft_ai_assisted: true }),
      ],
    });
    const load = vi.spyOn(proposalService, "invitePage")
      .mockResolvedValueOnce(response(pageData()))
      .mockResolvedValue(response(saved));
    const start = vi.spyOn(workflowService, "start").mockResolvedValue(response(run("waiting_for_approval")));
    const approve = vi.spyOn(workflowService, "approve").mockResolvedValue(response(run("completed")));
    const chain = vi.spyOn(aiService, "proposalDraft");
    open();
    expect(await screen.findByDisplayValue("Graph draft for Meera")).toBeInTheDocument();
    expect(start).toHaveBeenCalledWith(expect.anything(), "c1", ["k1", "k2"]);
    expect(approve).toHaveBeenCalledWith(expect.anything(), "run-g", ["k1", "k2"]);
    expect(load).toHaveBeenCalledTimes(2);
    expect(chain).not.toHaveBeenCalled();
    expect(screen.getByText("AI-assisted draft")).toBeInTheDocument();
    expect(screen.queryByText(/shortlist panel/i)).not.toBeInTheDocument();
  });

  it("falls back to one chain call per creator when the run fails", async () => {
    vi.stubEnv("VITE_AI_CHAINS_ENABLED", "true");
    vi.stubEnv("VITE_AI_WORKFLOW_ENABLED", "true");
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(response(pageData()));
    vi.spyOn(workflowService, "start").mockResolvedValue(response(run("needs_confirmation")));
    const approve = vi.spyOn(workflowService, "approve");
    const chain = vi.spyOn(aiService, "proposalDraft").mockResolvedValue(response(aiDraft("Chain note")));
    open();
    expect((await screen.findAllByDisplayValue("Chain note")).length).toBe(1);
    expect(chain).toHaveBeenCalledTimes(2);
    expect(approve).not.toHaveBeenCalled();
  });
});

describe("E05 Invite the shortlist (screens v8)", () => {
  it("lists the shortlist at their card, the committed total and the budget share", async () => {
    const load = vi.spyOn(proposalService, "invitePage").mockResolvedValue(response(pageData()));
    open();
    expect(await screen.findByRole("heading", { name: "Inviting 2 creators" })).toBeInTheDocument();
    expect(load).toHaveBeenCalledWith(expect.anything(), "c1", ["k1", "k2"]);
    expect(screen.getByRole("spinbutton", { name: "Your offer to Meera Iyer" })).toHaveValue(11000);
    expect(screen.getByRole("spinbutton", { name: "Your offer to Priya Nair" })).toHaveValue(18000);
    expect(screen.getAllByText("At card")).toHaveLength(2);
    expect(screen.getAllByText("₹29,000").length).toBeGreaterThan(0);
    expect(screen.getByText("10 % of budget if all accept · ₹2,71,000 left")).toBeInTheDocument();
    // AI off: the template, labelled as such, and no Regenerate.
    expect(screen.getByText("Template draft")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Regenerate" })).not.toBeInTheDocument();
  });

  it("warns below the card and blocks an offer above the cap", async () => {
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(response(pageData()));
    open();
    const priya = await screen.findByRole("spinbutton", { name: "Your offer to Priya Nair" });
    await userEvent.clear(priya);
    await userEvent.type(priya, "15000");
    expect(screen.getByText("Priya Nair is 17 % below their card")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Offer their card rate" }));
    expect(priya).toHaveValue(18000);
    await userEvent.clear(priya);
    await userEvent.type(priya, "19000");
    expect(screen.getByText("Priya Nair's offer is over your cap")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send 2 invitations" })).toBeDisabled();
  });

  it("with AI on, starts from the AI-assisted draft and sends its run so the proposal is marked", async () => {
    vi.stubEnv("VITE_AI_CHAINS_ENABLED", "true");
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(response(pageData()));
    const draft = vi
      .spyOn(aiService, "proposalDraft")
      .mockImplementation(async (_s, _c, creatorId) => response(aiDraft(`AI note for ${creatorId}`)));
    const invite = vi
      .spyOn(proposalService, "invite")
      .mockImplementation(async (_s, _c, body) => response({
        proposal_id: `p-${body.creator_id}`, creator_id: body.creator_id, status: "SUBMITTED",
        current_version: 1, amount: body.amount, ai_assisted: true, match_score_id: "m1", created_at: null,
      }));
    open();
    expect(await screen.findByDisplayValue("AI note for k1")).toBeInTheDocument();
    expect(screen.getByText("AI-assisted draft")).toBeInTheDocument();
    expect(draft).toHaveBeenCalledTimes(2);
    await userEvent.click(screen.getByRole("button", { name: "Regenerate" }));
    await waitFor(() => expect(draft).toHaveBeenCalledTimes(3));
    await userEvent.click(screen.getByRole("button", { name: "Send 2 invitations" }));
    await waitFor(() => expect(invite).toHaveBeenCalledTimes(2));
    expect(invite.mock.calls[0][2]).toEqual({
      creator_id: "k1", amount: 11000, message: "AI note for k1", status: "SUBMITTED", ai_draft_run_id: "run-1",
    });
    // Every invitation went out: on to E06 (the campaign's proposals).
    expect(await screen.findByText("E06 proposals inbox")).toBeInTheDocument();
  });

  it("waits for the AI drafts before Send or Save, so the template is not sent by accident", async () => {
    vi.stubEnv("VITE_AI_CHAINS_ENABLED", "true");
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(response(pageData()));
    let finish: (value: AxiosResponse<ProposalDraft>) => void = () => undefined;
    vi.spyOn(aiService, "proposalDraft").mockReturnValue(new Promise((resolve) => (finish = resolve)));
    open();
    expect(await screen.findByText("Waiting for the AI drafts to finish…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send 2 invitations" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save as draft" })).toBeDisabled();
    finish(response(aiDraft("AI note")));
    await waitFor(() => expect(screen.getByRole("button", { name: "Send 2 invitations" })).toBeEnabled());
  });

  it("keeps the template when the AI draft is not usable, and never overwrites an edit", async () => {
    vi.stubEnv("VITE_AI_CHAINS_ENABLED", "true");
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(response(pageData({ creators: [creator()] })));
    vi.spyOn(aiService, "proposalDraft").mockResolvedValue(
      response({ ...aiDraft("Hi"), source: "template", run_id: null }),
    );
    open("/c/c1/invite?creators=k1");
    expect(await screen.findByDisplayValue("Hi Meera Iyer, template.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Template draft")).toBeInTheDocument());
  });

  it("an unpublished campaign can only save drafts; one failure keeps the others", async () => {
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(response(pageData({ published: false })));
    const invite = vi
      .spyOn(proposalService, "invite")
      .mockImplementation(async (_s, _c, body) => {
        if (body.creator_id === "k2") throw conflict("Priya already has an open proposal.");
        return response({
          proposal_id: "p1", creator_id: "k1", status: "DRAFT", current_version: 1, amount: 11000,
          ai_assisted: false, match_score_id: "m1", created_at: null,
        });
      });
    open();
    expect(await screen.findByText("Publish the campaign to send")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send 2 invitations" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Save as draft" }));
    await waitFor(() => expect(invite).toHaveBeenCalledTimes(2));
    expect(invite.mock.calls[0][2].status).toBe("DRAFT");
    const status = await screen.findByRole("status");
    expect(within(status).getByText("Saved 1 draft")).toBeInTheDocument();
    expect(within(status).getByText("Priya Nair: Priya already has an open proposal.")).toBeInTheDocument();
  });

  it("shows an open proposal as not sendable and resumes a saved draft", async () => {
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(
      response(pageData({
        creators: [
          creator({ open_proposal: true }),
          creator({ creator_id: "k2", display_name: "Priya Nair", draft_proposal_id: "p2", draft_amount: 15000, draft_message: "Saved words" }),
        ],
      })),
    );
    open();
    expect(await screen.findByText("Already has an open proposal")).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Your offer to Meera Iyer" })).toBeDisabled();
    expect(screen.getByRole("spinbutton", { name: "Your offer to Priya Nair" })).toHaveValue(15000);
    expect(screen.getByDisplayValue("Saved words")).toBeInTheDocument();
    expect(screen.getByText("Saved draft")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send 1 invitation" })).toBeEnabled();
  });

  it("keeps a saved draft's amount but offers the card price in one click (Harish x Charge)", async () => {
    // Saved before the card-price rule at his cheapest line (Reel 67,000); his card for
    // Reel + Video is 1,89,000. Nobody can tell whether the brand typed 67,000, so it stays.
    vi.spyOn(proposalService, "invitePage").mockResolvedValue(
      response(pageData({
        cap: 275000,
        creators: [
          creator({ display_name: "Harish Bali", card_total: 189000, draft_proposal_id: "p1", draft_amount: 67000, draft_message: "Saved words" }),
          creator({ creator_id: "k2", display_name: "Priya Nair", card_total: 18000, draft_proposal_id: "p2", draft_amount: 18000, draft_message: "At card" }),
        ],
      })),
    );
    const user = userEvent.setup();
    open();
    const harish = await screen.findByRole("spinbutton", { name: "Your offer to Harish Bali" });
    expect(harish).toHaveValue(67000);
    expect(screen.getByText("Your saved draft offers ₹67,000. Card price is ₹1,89,000.")).toBeInTheDocument();
    // A draft already at the card says nothing.
    expect(screen.queryByText(/Your saved draft offers ₹18,000/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use card price" }));
    expect(harish).toHaveValue(189000);
    expect(screen.queryByText(/Your saved draft offers/)).not.toBeInTheDocument();
  });

  it("without chosen creators, points back to the list", () => {
    open("/c/c1/invite");
    expect(screen.getByText("Nobody to invite yet")).toBeInTheDocument();
  });
});
