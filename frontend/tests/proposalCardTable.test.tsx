import { render, screen, within } from "@testing-library/react";
import { AxiosHeaders, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ProposalDetailPage } from "@/pages/dashboard/proposals/ProposalDetailPage";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ProposalDetail, Side } from "@/services/Proposals/types";

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: "OK", headers: {}, config: { headers: new AxiosHeaders() } };
}

// Harish x Taj Giveaway: Reel 67,000 + Story 25,000 + Video 1,22,000 = 2,14,000 at his rates;
// his "YouTube + Instagram combo" bundle covers it for 2,02,000. The brand offered 2,14,000.
const lines = [
  { content_type: "INSTAGRAM_REEL", quantity: 1 },
  { content_type: "INSTAGRAM_STORY", quantity: 1 },
  { content_type: "YOUTUBE_VIDEO", quantity: 1 },
];

function proposal(side: Side): ProposalDetail {
  return {
    id: "p1",
    campaign: { id: "c1", title: "Taj Hotels Giveaway", status: "PUBLISHED" },
    brand: { id: "b1", name: "Taj Hotels" },
    creator: { id: "k1", name: "Harish Bali" },
    status: "SUBMITTED",
    initiated_by: "BRAND",
    my_side: side,
    box: side === "BRAND" ? "outgoing" : "incoming",
    amount: 214000,
    currency: "INR",
    current_version: 1,
    collaboration_model: "PAID",
    collaboration_id: null,
    ai_assisted: false,
    last_actor: "BRAND",
    waiting_on: side === "BRAND" ? "THEM" : "ME",
    opening_amount: 214000,
    match: null,
    created_at: "2026-11-29T10:00:00Z",
    updated_at: "2026-11-29T10:00:00Z",
    message: "Hi Harish",
    deliverables: lines,
    match_score_id: null,
    responded_at: null,
    context: {
      card_lines: [
        { content_type: "INSTAGRAM_REEL", quantity: 1, platform: null, unit_rate: 67000, line_total: 67000 },
        { content_type: "INSTAGRAM_STORY", quantity: 1, platform: null, unit_rate: 25000, line_total: 25000 },
        { content_type: "YOUTUBE_VIDEO", quantity: 1, platform: null, unit_rate: 122000, line_total: 122000 },
      ],
      card_adjustments: [
        { kind: "BUNDLE", label: "YouTube + Instagram combo", amount: -12000, covers_lines: false },
      ],
      card_total: 202000,
      cap: null,
      budget_max: 2250000,
      starts_on: null,
      ends_on: null,
      exclusivity_days: null,
      exclusivity_scope: null,
      constraints: [],
      geographies: [],
      languages: [],
      brand_industry: null,
      brand_city: null,
      brand_website: null,
      brand_description: null,
      brand_verified: false,
      brand_contact: null,
      payment_terms_days: null,
      creator_headline: null,
      creator_city: null,
      match: null,
    },
    versions: [
      { version_no: 1, amount: 214000, currency: "INR", deliverables: lines, message: "Hi Harish", created_by_role: "BRAND", created_at: "2026-11-29T10:00:00Z" },
    ],
    messages: [],
    permissions: {
      can_counter: true,
      can_accept: side === "CREATOR",
      can_reject: side === "CREATOR",
      can_withdraw: side === "BRAND",
      can_message: true,
    },
  };
}

function open() {
  return render(
    <MemoryRouter initialEntries={["/p/p1"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/p/:id" element={<ProposalDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe("C02 / E06 the card table adds up to the card total (row 6)", () => {
  it.each(["BRAND", "CREATOR"] as const)(
    "%s side: itemised lines, the bundle as a line, and the card total, all agreeing",
    async (side) => {
      vi.spyOn(proposalService, "get").mockResolvedValue(response(proposal(side)));
      open();
      const table = await screen.findByRole("table");
      expect(within(table).getByText("₹67,000")).toBeInTheDocument();
      const bundle = within(table).getByRole("row", { name: /Bundle: YouTube \+ Instagram combo/ });
      expect(within(bundle).getByText("−₹12,000")).toBeInTheDocument();
      const total = within(table).getByRole("row", { name: /Card total/ });
      expect(within(total).getByText("₹2,02,000")).toBeInTheDocument();
      // The same total in the "card for this bundle" box beside the offer.
      expect(
        screen.getByText(side === "BRAND" ? "Their card for this bundle" : "Your card for this bundle"),
      ).toBeInTheDocument();
      expect(screen.getAllByText("₹2,02,000").length).toBeGreaterThanOrEqual(2);
      // The offer is labelled from each side: the brand's own offer is the creator's "their".
      expect(screen.getByText(side === "BRAND" ? "Your offer" : "Their offer")).toBeInTheDocument();
    },
  );
});
