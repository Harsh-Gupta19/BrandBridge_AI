import { describe, expect, it } from "vitest";

import { navItemsFor, paths, roleForPath } from "@/app/paths";
import { hitLink, type Hit, kindOrder, proposalHits } from "@/features/search/searchHits";
import { trans } from "@/i18n";
import type { ProposalSummary } from "@/services/Proposals/types";

const d = paths.dashboard;
const ID = "11111111-2222-3333-4444-555555555555";

const labels = (role: "CREATOR" | "BRAND") => navItemsFor(role).map((i) => trans(i.labelKey));
/** The menu items highlighted on a URL. */
const active = (role: "CREATOR" | "BRAND", pathname: string) =>
  navItemsFor(role)
    .filter((item) => item.isActive(pathname))
    .map((item) => trans(item.labelKey));

describe("the menu per role (v8 shell, row 2)", () => {
  it("lists the creator's sections in the mockup's order", () => {
    expect(labels("CREATOR")).toEqual([
      "Home",
      "Opportunities",
      "Proposals",
      "Collaborations",
      "Knowledge",
      "Wall",
      "My profile",
    ]);
  });

  it("lists the brand's sections in the mockup's order", () => {
    expect(labels("BRAND")).toEqual([
      "Home",
      "Campaigns",
      "Discover",
      "Proposals",
      "Collaborations",
      "Knowledge",
      "Wall",
      "Brand profile",
    ]);
  });

  it("falls back to the brand menu when the role is unknown", () => {
    expect(navItemsFor(null)).toBe(navItemsFor("BRAND"));
  });

  it("puts the needs-action badges on Proposals and Collaborations only", () => {
    for (const role of ["CREATOR", "BRAND"] as const) {
      const badges = navItemsFor(role)
        .filter((item) => item.badge)
        .map((item) => [trans(item.labelKey), item.badge]);
      expect(badges).toEqual([
        ["Proposals", "proposals"],
        ["Collaborations", "collaborations"],
      ]);
    }
  });

  it("opens every item on a page, and highlights that item there", () => {
    for (const role of ["CREATOR", "BRAND"] as const) {
      for (const item of navItemsFor(role)) {
        expect(item.to.startsWith("/dashboard/")).toBe(true);
        expect(active(role, item.to)).toEqual([trans(item.labelKey)]);
      }
    }
  });
});

describe("which brand item is highlighted", () => {
  it.each([
    [d.home, "Home"],
    [d.brandPortal, "Home"],
    [d.brandSetup.accounts, "Home"],
    [d.brandSetup.found, "Home"],
    [d.brandSetup.complete, "Home"],
    [d.campaigns, "Campaigns"],
    [d.newCampaign.root, "Campaigns"],
    [d.campaignDetail(ID), "Campaigns"],
    [d.newCampaign.describe(ID), "Campaigns"],
    [d.newCampaign.review(ID), "Campaigns"],
    [d.newCampaign.discovery(ID), "Campaigns"],
    [d.campaignResults(ID), "Campaigns"],
    [d.recommendations, "Discover"],
    [d.campaignRecommendations(ID), "Discover"],
    [d.campaignWhyCreator(ID, ID), "Discover"],
    [d.campaignExclusions(ID), "Discover"],
    [d.campaignApproval(ID), "Discover"],
    [d.campaignInvite(ID).split("?")[0], "Discover"],
    [d.creators, "Discover"],
    [d.creatorDetail(ID), "Discover"],
    [d.proposals, "Proposals"],
    [d.proposalDetail(ID), "Proposals"],
    [d.collaborations, "Collaborations"],
    [d.collaborationDetail(ID), "Collaborations"],
    [d.brandSetup.products, "Knowledge"],
    [d.wall, "Wall"],
    [d.wallMe, "Wall"],
    [d.wallPost(ID), "Wall"],
    [d.brandSetup.company, "Brand profile"],
  ])("%s -> %s", (pathname, label) => {
    expect(active("BRAND", pathname)).toEqual([label]);
  });
});

describe("which creator item is highlighted", () => {
  it.each([
    [d.home, "Home"],
    [d.creatorPortal, "Home"],
    [d.creatorSetup.accounts, "Home"],
    [d.creatorSetup.ratesAvailability, "Home"],
    [d.creatorSetup.review, "Home"],
    [d.opportunities, "Opportunities"],
    [d.opportunityDetail(ID), "Opportunities"],
    [d.opportunityApply(ID), "Opportunities"],
    [d.brandView(ID), "Opportunities"],
    [d.proposals, "Proposals"],
    [d.proposalDetail(ID), "Proposals"],
    [d.collaborations, "Collaborations"],
    [d.collaborationDetail(ID), "Collaborations"],
    [d.knowledge, "Knowledge"],
    [d.opportunityKnowledge(ID), "Knowledge"],
    [d.wall, "Wall"],
    [d.wallMe, "Wall"],
    [d.wallPost(ID), "Wall"],
    [d.myProfile, "My profile"],
    [d.myAvailability, "My profile"],
  ])("%s -> %s", (pathname, label) => {
    expect(active("CREATOR", pathname)).toEqual([label]);
  });
});

describe("pages reached from the header, not the menu", () => {
  it.each([d.search, d.notifications, d.settings])(
    "%s highlights nothing",
    (pathname) => {
      expect(active("BRAND", pathname)).toEqual([]);
      expect(active("CREATOR", pathname)).toEqual([]);
    },
  );
});

describe("the role a page belongs to", () => {
  it.each([
    [d.creatorPortal, "CREATOR"],
    [d.opportunities, "CREATOR"],
    [d.opportunityDetail(ID), "CREATOR"],
    [d.myProfile, "CREATOR"],
    [d.creatorSetup.basics, "CREATOR"],
    [d.opportunitySuggestions, "CREATOR"],
    [d.brandPortal, "BRAND"],
    [d.brandSetup.company, "BRAND"],
    [d.campaigns, "BRAND"],
    [d.campaignRecommendations(ID), "BRAND"],
    [d.recommendations, "BRAND"],
  ] as const)("%s belongs to %s", (pathname, role) => {
    expect(roleForPath(pathname)).toBe(role);
  });

  it.each([
    d.home,
    d.proposals,
    d.proposalDetail(ID),
    d.collaborations,
    d.wall,
    d.search,
    d.notifications,
    d.settings,
    d.creatorDetail(ID),
  ])("%s is shared by both roles", (pathname) => {
    expect(roleForPath(pathname)).toBeNull();
  });
});

describe("what each role searches", () => {
  it("leaves other creators out of a creator's search", () => {
    expect(kindOrder("CREATOR")).toEqual(["campaigns", "brands", "proposals", "products"]);
    expect(kindOrder("BRAND")).toEqual(["creators", "campaigns", "proposals", "brands", "products"]);
  });
});

describe("where a search result opens", () => {
  const hit = (over: Partial<Hit>): Hit => ({
    kind: "campaigns",
    id: ID,
    title: "Millet Munchies",
    subtitle: null,
    reason: "name",
    similarity: null,
    tags: [],
    brand_id: "brand-1",
    campaign_id: ID,
    ...over,
  });

  it("opens a campaign as an opportunity for a creator", () => {
    expect(hitLink(hit({}), "CREATOR")).toBe(d.opportunityDetail(ID));
  });

  it("opens only the brand's own campaign for a brand", () => {
    expect(hitLink(hit({}), "BRAND", "brand-1")).toBe(d.campaignDetail(ID));
    expect(hitLink(hit({}), "BRAND", "brand-2")).toBeNull();
    expect(hitLink(hit({}), "BRAND", null)).toBeNull();
  });

  it("opens a brand through its published campaign for a creator, or not at all", () => {
    expect(hitLink(hit({ kind: "brands" }), "CREATOR")).toBe(d.brandView(ID));
    expect(hitLink(hit({ kind: "brands", campaign_id: null }), "CREATOR")).toBeNull();
  });

  it("opens the brand's own profile and products for a brand", () => {
    expect(hitLink(hit({ kind: "brands" }), "BRAND", "brand-1")).toBe(d.brandSetup.company);
    expect(hitLink(hit({ kind: "products" }), "BRAND", "brand-1")).toBe(d.brandSetup.products);
    expect(hitLink(hit({ kind: "brands" }), "BRAND", "brand-2")).toBeNull();
  });

  it("opens creators and proposals for both roles", () => {
    for (const role of ["CREATOR", "BRAND"] as const) {
      expect(hitLink(hit({ kind: "creators" }), role)).toBe(d.creatorDetail(ID));
      expect(hitLink(hit({ kind: "proposals" }), role)).toBe(d.proposalDetail(ID));
    }
  });
});

describe("the user's proposals as search results", () => {
  const proposal = (over: Partial<ProposalSummary>): ProposalSummary => ({
    id: "p1",
    campaign: { id: "c1", title: "Millet Munchies Diwali", status: "PUBLISHED" },
    brand: { id: "b1", name: "Aurum Foods" },
    creator: { id: "k1", name: "Priya Nair" },
    status: "COUNTER_OFFER",
    initiated_by: "BRAND",
    my_side: "CREATOR",
    box: "incoming",
    amount: 18000,
    currency: "INR",
    current_version: 2,
    collaboration_model: "PAID",
    collaboration_id: null,
    ai_assisted: false,
    last_actor: "BRAND",
    waiting_on: "ME",
    opening_amount: 15000,
    match: null,
    created_at: null,
    updated_at: null,
    ...over,
  });

  it("matches the campaign title or the other party, every word", () => {
    const items = [proposal({}), proposal({ id: "p2", campaign: { id: "c2", title: "Ragi chips", status: "PUBLISHED" } })];
    expect(proposalHits(items, "millet").map((h) => h.id)).toEqual(["p1"]);
    expect(proposalHits(items, "aurum").map((h) => h.id)).toEqual(["p1", "p2"]);
    expect(proposalHits(items, "aurum ragi").map((h) => h.id)).toEqual(["p2"]);
    expect(proposalHits(items, "zzz")).toEqual([]);
    expect(proposalHits(items, "a")).toEqual([]);
  });

  it("names the other party and keeps the status", () => {
    const [h] = proposalHits([proposal({})], "millet");
    expect(h.kind).toBe("proposals");
    expect(h.title).toBe("Millet Munchies Diwali · v2");
    expect(h.subtitle).toContain("Aurum Foods");
    expect(h.status).toBe("COUNTER_OFFER");
  });
});

describe("ranked search hits in the palette", () => {
  it("splits main's ranked list into groups, keeping the order", async () => {
    const { rankedGroups } = await import("@/features/search/searchHits");
    const item = (kind: "brand" | "campaign" | "creator", id: string, lexical: number) => ({
      kind,
      id,
      title: id,
      snippet: "text",
      brand_id: kind === "campaign" ? "brand-1" : null,
      semantic_similarity: 0.8,
      lexical_score: lexical,
      rank_score: 0.03,
      reason: "",
    });
    const groups = rankedGroups({
      query: "millet",
      items: [item("campaign", "c1", 1), item("brand", "b1", 0), item("campaign", "c2", 0)],
      counts: { brand: 1, campaign: 2, creator: 0 },
      total: 3,
      corpus_version: "v",
    });
    expect(groups.campaigns?.map((h) => h.id)).toEqual(["c1", "c2"]);
    expect(groups.campaigns?.[0]).toMatchObject({ reason: "name", brand_id: "brand-1" });
    expect(groups.campaigns?.[1].reason).toBe("similar");
    // A brand hit is its own brand, so a brand user can open it only when it is theirs.
    expect(groups.brands?.[0]).toMatchObject({ brand_id: "b1", campaign_id: null });
    expect(groups.creators).toBeUndefined();
  });
});
