import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  BadgeCheck,
  Building2,
  CalendarX2,
  Columns2,
  CornerDownLeft,
  FileText,
  History,
  IndianRupee,
  type LucideIcon,
  Mail,
  Megaphone,
  Plus,
  Search,
} from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { Kbd } from "@/components/ui/kbd";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuthStore } from "@/features/auth/authStore";
import { InitialsAvatar, MatchPill } from "@/features/matching/MatchParts";
import { percent, rupees, ruleName, toneOf } from "@/features/matching/format";
import { Highlight } from "@/features/search/Highlight";
import {
  queryWords,
  readRecent,
  readSearchCampaign,
  rememberSearch,
  rememberSearchCampaign,
  searchResultsPath,
} from "@/features/search/searchWords";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import type { CampaignSummary } from "@/services/Campaigns/types";
import { matchingService } from "@/services/Matching/matchingService";
import type { NamedLeftOutRow } from "@/services/Matching/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ProposalSummary } from "@/services/Proposals/types";
import { searchService } from "@/services/Search/searchService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./SearchPalette.module.scss";

const MIN_QUERY = 2;
const DEBOUNCE_MS = 250;
const CAMPAIGN_ROWS = 5;
const CREATOR_ROWS = 3;
const SIDE_ROWS = 3;
export const SEARCH_INPUT_ID = "header-search";

// One row the keyboard can land on.
interface Entry {
  id: string;
  group: string;
  Icon?: LucideIcon;
  lead?: ReactNode;
  title: ReactNode;
  hint?: ReactNode;
  right?: ReactNode;
  run: (shift: boolean) => void;
}

interface Action {
  key: "editRates" | "blockDates" | "newCampaign";
  Icon: LucideIcon;
  to: string;
}

const CREATOR_ACTIONS: Action[] = [
  { key: "editRates", Icon: IndianRupee, to: paths.dashboard.creatorSetup.ratesAvailability },
  { key: "blockDates", Icon: CalendarX2, to: paths.dashboard.creatorSetup.ratesAvailability },
];
const BRAND_ACTIONS: Action[] = [{ key: "newCampaign", Icon: Plus, to: paths.dashboard.newCampaign.root }];

const normal = (q: string) => q.trim().split(/\s+/).join(" ");

/** About 70 characters of `text` around the first searched word, "…" where it was cut. */
function around(text: string | null | undefined, words: string[], width = 70): string {
  const flat = (text ?? "").replace(/\s+/g, " ").trim();
  if (!flat) return "";
  const lower = flat.toLowerCase();
  const at = words.map((w) => lower.indexOf(w.toLowerCase())).filter((i) => i >= 0).sort((a, b) => a - b)[0];
  if (at === undefined || flat.length <= width) return flat.length <= width ? flat : `${flat.slice(0, width)}…`;
  const start = Math.max(0, at - 20);
  const cut = flat.slice(start, start + width);
  return `${start > 0 ? "…" : ""}${cut}${start + width < flat.length ? "…" : ""}`;
}

function matchesWords(values: (string | null | undefined)[], words: string[]): boolean {
  const text = values.filter(Boolean).join(" ").toLowerCase();
  return words.length > 0 && words.some((w) => text.includes(w.toLowerCase()));
}

/** "10 Oct, 21:12". */
const when = (value: string) => {
  const at = new Date(value);
  if (Number.isNaN(at.getTime())) return "";
  return `${at.toLocaleDateString("en-IN", { day: "numeric", month: "short" })}, ${at.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
};

const proposalStatus = (status: string) => {
  const key = `proposals.status.${status}` as TranslationKey;
  const text = trans(key);
  return text === key ? status.replace(/_/g, " ").toLowerCase() : text;
};

/** "budget 2, followers 1". */
const ruleCounts = (byRule: Record<string, number>) =>
  Object.entries(byRule)
    .sort((a, b) => b[1] - a[1])
    .map(([rule, n]) => `${ruleName(rule).toLowerCase()} ${n}`)
    .join(", ");

/** Left-out creators whose name starts with the words, shown after the ranked ones. */
const NAMED_ROWS = 2;
const namedPartial = (page: { named_left_out?: NamedLeftOutRow[] } | undefined) =>
  (page?.named_left_out ?? []).filter((r) => r.name_match === "partial").slice(0, NAMED_ROWS);

/** "Left out of this campaign: budget, followers" for a creator found by name. */
const leftOutLine =(r: NamedLeftOutRow) =>
  r.reasons.length
    ? trans("universalSearch.leftOutBy", { rules: r.reasons.map((x) => ruleName(x.rule).toLowerCase()).join(", ") })
    : trans("universalSearch.leftOutNoRule");

/** A04 (creator) / A04b (brand) · Universal search: the header search box and its palette.
 * A creator's search works like Opportunities (campaigns and brands, best for her first); a
 * brand's search works like Discover (creators ranked for the campaign in "Ranked for"). Its own
 * campaigns and proposals are places to jump to. ⌘K / Ctrl+K from any page. */
export function SearchPalette() {
  const role = useAuthStore((s) => s.activeRole);
  const profiles = useAuthStore((s) => s.profiles);
  const isCreator = role === "CREATOR";
  const { navigateTo } = useAppNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const term = normal(query);
  const searching = term.length >= MIN_QUERY;
  const words = useMemo(() => queryWords(term), [term]);

  const campaigns = useApi(matchingService.searchCampaigns);
  const creators = useApi(matchingService.searchCreators);
  const plain = useApi(searchService.search);
  const docs = useApi(searchService.documents);
  const proposals = useApi(proposalService.list);
  const mine = useApi(campaignService.listMine);
  const opportunities = useApi(matchingService.opportunities);
  const [campaignId, setCampaignId] = useState<string | null>(() => readSearchCampaign());

  // The brand's live campaigns: the one picked before, else the first.
  const live = useMemo(() => (mine.data ?? []).filter((c) => c.status === "PUBLISHED"), [mine.data]);
  const rankedFor = live.find((c) => c.id === campaignId) ?? live[0] ?? null;

  // ⌘K / Ctrl+K focuses the box and opens the palette from any page.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // The places to jump to load once, when the palette first opens.
  const { execute: loadProposals } = proposals;
  const { execute: loadMine } = mine;
  const { execute: loadOpportunities } = opportunities;
  const loadedFor = useRef<string | null>(null);
  useEffect(() => {
    if (!open || !role || loadedFor.current === role) return;
    loadedFor.current = role;
    void loadProposals("all");
    // Before typing, the palette offers her best campaigns (B11) or the brand's own campaigns.
    if (isCreator) void loadOpportunities();
    else void loadMine();
  }, [open, role, isCreator, loadProposals, loadMine, loadOpportunities]);

  // Search a moment after typing stops; useApi cancels the request before.
  const { execute: findCampaigns } = campaigns;
  const { execute: findCreators } = creators;
  const { execute: findPlain } = plain;
  const { execute: findDocs } = docs;
  const rankedId = rankedFor?.id ?? null;
  const mineLoaded = mine.data !== undefined;
  useEffect(() => {
    if (!open || !searching) return;
    const timer = window.setTimeout(() => {
      if (isCreator) void findCampaigns({ q: term, limit: CAMPAIGN_ROWS });
      else if (rankedId) void findCreators(rankedId, { q: term, limit: CREATOR_ROWS });
      else if (mineLoaded) void findPlain(term, "creator");
      void findDocs(term);
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [open, searching, term, isCreator, rankedId, mineLoaded, findCampaigns, findCreators, findPlain, findDocs]);

  const close = () => {
    setOpen(false);
    inputRef.current?.blur();
  };
  const go = (to: string, remember = true) => {
    if (remember) rememberSearch(term);
    setOpen(false);
    setQuery("");
    inputRef.current?.blur();
    navigateTo(to);
  };
  const seeAll = () => go(searchResultsPath(term, isCreator ? null : rankedId));

  const creatorData = campaigns.data && normal(campaigns.data.query) === term ? campaigns.data : undefined;
  const brandData = creators.data && normal(creators.data.query) === term && creators.data.campaign?.id === rankedId ? creators.data : undefined;
  const plainData = plain.data && normal(plain.data.query) === term ? plain.data : undefined;
  const docData = docs.data && normal(docs.data.query) === term ? docs.data : undefined;

  const entries = useMemo<Entry[]>(() => {
    const out: Entry[] = [];
    const actions = isCreator ? CREATOR_ACTIONS : BRAND_ACTIONS;
    const actionEntries = actions.map<Entry>((a) => ({
      id: `action-${a.key}`,
      group: trans("universalSearch.groups.actions"),
      Icon: a.Icon,
      title: trans(`universalSearch.actions.${a.key}.label`),
      hint: trans(`universalSearch.actions.${a.key}.hint`),
      right: <Kbd>{trans(`universalSearch.actions.${a.key}.key`)}</Kbd>,
      run: () => go(a.to, false),
    }));
    const documentEntries = (docData?.items ?? []).map<Entry>((doc) => ({
      id: `document-${doc.document_id}`,
      group: trans(isCreator ? "universalSearch.groups.documents" : "universalSearch.groups.yourDocuments"),
      Icon: FileText,
      title: doc.title,
      hint: <Highlight text={[doc.page != null ? `p.${doc.page}` : null, `“${doc.snippet}”`].filter(Boolean).join(" · ")} words={words} />,
      right: doc.page != null ? <Badge variant="outline">p.{doc.page}</Badge> : undefined,
      run: () => go(paths.dashboard.knowledge),
    }));
    const proposalLine = (p: ProposalSummary) => {
      const date = p.updated_at ? when(p.updated_at) : "";
      return p.current_version > 1 && p.opening_amount != null && p.amount != null && p.opening_amount !== p.amount
        ? trans("universalSearch.proposalCountered", {
            version: p.current_version,
            who: trans(p.last_actor === p.my_side ? "universalSearch.youWord" : "universalSearch.theyWord"),
            amount: rupees(p.amount),
            opening: rupees(p.opening_amount),
            date,
          })
        : trans("universalSearch.proposalPlain", { version: p.current_version, amount: rupees(p.amount), date });
    };
    const creatorProposal = (p: ProposalSummary): Entry => ({
      id: `proposal-${p.id}`,
      group: trans("universalSearch.groups.proposals"),
      Icon: FileText,
      title: <Highlight text={p.campaign.title} words={words} />,
      hint: proposalLine(p),
      right: <Badge variant="outline" className={common.badgeWarning}>{proposalStatus(p.status)}</Badge>,
      run: () => go(paths.dashboard.proposalDetail(p.id)),
    });
    const brandProposal = (p: ProposalSummary): Entry => ({
      id: `proposal-${p.id}`,
      group: trans("universalSearch.groups.yourProposals"),
      Icon: Mail,
      title: `${p.creator.name ?? "—"}${p.amount != null ? ` · ₹${rupees(p.amount)}` : ""}`,
      hint: `${p.campaign.title} · ${proposalLine(p)}`,
      right: p.waiting_on === "ME"
        ? <Badge variant="secondary">{trans("universalSearch.waitingOnYou")}</Badge>
        : <Badge variant="outline">{proposalStatus(p.status)}</Badge>,
      run: () => go(paths.dashboard.proposalDetail(p.id)),
    });
    const ownCampaign = (c: CampaignSummary): Entry => {
      const isLive = c.status === "PUBLISHED";
      return {
        id: `mine-${c.id}`,
        group: trans("universalSearch.groups.yourCampaigns"),
        Icon: Columns2,
        title: <Highlight text={c.title} words={words} />,
        hint: trans("universalSearch.campaignLine", {
          state: isLive ? trans("universalSearch.live") : c.status.toLowerCase(),
          matched: c.matched,
          invited: c.invited,
        }),
        right: isLive ? <Badge variant="outline" className={common.badgeSuccess}>{trans("universalSearch.live")}</Badge> : undefined,
        run: () => go(isLive ? paths.dashboard.campaignRecommendations(c.id) : paths.dashboard.campaignDetail(c.id)),
      };
    };

    // Before typing: recent searches, then the places she or the brand most likely wants next
    // (A04 lists the same groups once a word is typed).
    if (!searching) {
      for (const recent of readRecent()) {
        out.push({
          id: `recent-${recent}`,
          group: trans("universalSearch.groups.recent"),
          Icon: History,
          title: recent,
          run: () => setQuery(recent),
        });
      }
      const waitingFirst = [...(proposals.data?.items ?? [])]
        .filter((p: ProposalSummary) => p.status !== "DRAFT")
        .sort((a, b) => Number(b.waiting_on === "ME") - Number(a.waiting_on === "ME"))
        .slice(0, SIDE_ROWS);
      if (isCreator) {
        const best = opportunities.data?.recommended.length ? opportunities.data.recommended : (opportunities.data?.worth_a_look ?? []);
        for (const c of best.slice(0, SIDE_ROWS)) {
          out.push({
            id: `campaign-${c.campaign_id}`,
            group: trans("universalSearch.groups.forYou"),
            Icon: Megaphone,
            title: c.title ?? "—",
            hint: [c.brand_name, c.budget_per_creator != null ? trans("universalSearch.capLine", { amount: rupees(c.budget_per_creator) }) : null]
              .filter(Boolean)
              .join(" · "),
            right: (
              <span className={styles.matchRight}>
                <MatchPill value={c.reciprocal_score} label={false} />
                <span className={styles.openWord}>{trans("universalSearch.open")}</span>
              </span>
            ),
            run: () => go(paths.dashboard.match(c.campaign_id, c.creator_id), false),
          });
        }
        out.push(...waitingFirst.map(creatorProposal));
      } else {
        const own = [...(mine.data ?? [])]
          .sort((a, b) => Number(b.status === "PUBLISHED") - Number(a.status === "PUBLISHED"))
          .slice(0, SIDE_ROWS);
        out.push(...own.map(ownCampaign), ...waitingFirst.map(brandProposal));
      }
      return [...out, ...actionEntries];
    }

    const proposalRows = (proposals.data?.items ?? [])
      .filter((p: ProposalSummary) => matchesWords([p.campaign.title, p.brand.name, p.creator.name], words))
      .slice(0, SIDE_ROWS);

    if (isCreator) {
      for (const c of creatorData?.campaigns ?? []) {
        out.push({
          id: `campaign-${c.campaign_id}`,
          group: trans("universalSearch.groups.campaigns"),
          Icon: Megaphone,
          title: <Highlight text={c.title} words={words} />,
          hint: (
            <Highlight
              text={c.in_collaboration
                ? trans("universalSearch.collaborationLine", { brand: c.brand_name ?? "—" })
                : [c.brand_name, c.search.snippet ? `“${around(c.search.snippet, words)}”` : null,
                    c.budget_per_creator != null ? trans("universalSearch.capLine", { amount: rupees(c.budget_per_creator) }) : null]
                    .filter(Boolean)
                    .join(" · ")}
              words={words}
            />
          ),
          right: c.in_collaboration ? (
            <Badge variant="outline" className={common.badgeSuccess}>{trans("universalSearch.signed")}</Badge>
          ) : (
            <span className={styles.matchRight}>
              <MatchPill value={c.reciprocal_score} label={false} />
              <span className={styles.openWord}>{trans("universalSearch.open")}</span>
            </span>
          ),
          run: () =>
            go(c.in_collaboration && c.collaboration_id
              ? paths.dashboard.collaborationDetail(c.collaboration_id)
              : paths.dashboard.match(c.campaign_id, c.creator_id)),
        });
      }
      for (const b of (creatorData?.brands ?? []).slice(0, SIDE_ROWS)) {
        out.push({
          id: `brand-${b.id}`,
          group: trans("universalSearch.groups.brands"),
          Icon: Building2,
          title: <Highlight text={b.brand_name} words={words} />,
          hint: (
            <Highlight
              text={[b.industry, b.city, b.open_campaigns === 1
                ? trans("universalSearch.openCampaign")
                : trans("universalSearch.openCampaigns", { count: b.open_campaigns })]
                .filter(Boolean)
                .join(" · ")}
              words={words}
            />
          ),
          run: () => go(paths.dashboard.brandPublic(b.id)),
        });
      }
      out.push(...proposalRows.map(creatorProposal));
      return [...out, ...documentEntries, ...actionEntries];
    }

    // Brand: creators ranked for the campaign, then its own campaigns and proposals.
    if (rankedId) {
      // A creator typed by name who is left out is still listed, with the rules; ↵ opens their
      // profile. An exact name comes first; names that start with the words ("harshit" →
      // "Harshit Gupta") follow the ranked creators, at most NAMED_ROWS, the rest on "See all".
      const named = brandData?.named_left_out ?? [];
      const leftOutEntry = (r: NamedLeftOutRow): Entry => ({
        id: `left-out-${r.creator_id}`,
        group: trans("universalSearch.groups.creators"),
        lead: <InitialsAvatar name={r.creator_name ?? "—"} tone={toneOf(r.creator_id)} />,
        title: (
          <span className={styles.nameLine}>
            <Highlight text={r.creator_name ?? "—"} words={words} />
            <Badge variant="outline" className={common.badgeWarning}>{trans("universalSearch.leftOutBadge")}</Badge>
          </span>
        ),
        hint: leftOutLine(r),
        run: () => go(paths.dashboard.campaignCreator(rankedId, r.creator_id)),
      });
      out.push(...named.filter((r) => r.name_match === "exact").map(leftOutEntry));
      for (const r of brandData?.items ?? []) {
        out.push({
          id: `creator-${r.creator_id}`,
          group: trans("universalSearch.groups.creators"),
          lead: <span className={styles.position}>{r.position}</span>,
          title: (
            <span className={styles.nameLine}>
              <Highlight text={r.creator_name ?? "—"} words={words} />
              {r.verified && (
                <Badge variant="outline" className={common.badgeSuccess}>
                  <BadgeCheck aria-hidden />
                  {trans("matching.discover.verified")}
                </Badge>
              )}
            </span>
          ),
          hint: (
            <Highlight
              text={[r.creator?.city, r.creator?.platforms.map((p) => trans(`matching.discover.platformNames.${p as "INSTAGRAM"}`)).join(", "),
                r.search.snippet ? `“${around(r.search.snippet, words, 50)}”` : null]
                .filter(Boolean)
                .join(" · ")}
              words={words}
            />
          ),
          right: (
            <span className={styles.matchRight}>
              <span className={styles.sides}>
                <span>{trans("universalSearch.you", { value: percent(r.brand_side_score) })}</span>
                <span>{trans("universalSearch.her", { value: percent(r.creator_side_score) })}</span>
              </span>
              <MatchPill value={r.reciprocal_score} label={false} />
            </span>
          ),
          // ↵ → E02 Why this creator; Shift ↵ → E04 the creator's profile.
          run: (shift) =>
            go(shift ? paths.dashboard.campaignCreator(rankedId, r.creator_id) : paths.dashboard.match(rankedId, r.creator_id)),
        });
      }
      out.push(...namedPartial(brandData).map(leftOutEntry));
    } else {
      for (const hit of (plainData?.items ?? []).slice(0, CREATOR_ROWS)) {
        out.push({
          id: `creator-${hit.id}`,
          group: trans("universalSearch.groups.creators"),
          lead: <InitialsAvatar name={hit.title} tone={toneOf(hit.id)} />,
          title: <Highlight text={hit.title} words={words} />,
          hint: trans("universalSearch.noCampaignHint"),
          run: () => go(paths.dashboard.newCampaign.root),
        });
      }
    }
    out.push(
      ...(mine.data ?? []).filter((c) => matchesWords([c.title, c.product_name], words)).slice(0, SIDE_ROWS).map(ownCampaign),
      ...proposalRows.map(brandProposal),
    );
    return [...out, ...documentEntries, ...actionEntries];
    // `go` only closes the palette and navigates; it does not change what is listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isCreator, searching, words, creatorData, brandData, plainData, docData, proposals.data, mine.data,
    opportunities.data, rankedId]);

  useEffect(() => setActive(0), [entries]);
  useEffect(() => {
    if (open) document.getElementById(`palette-option-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  const loading = searching && (isCreator
    ? !creatorData && !campaigns.error
    : rankedId ? !brandData && !creators.error : !plainData && !plain.error);
  const error = isCreator ? campaigns.error : rankedId ? creators.error : plain.error;
  const firstGroup = isCreator ? trans("universalSearch.groups.campaigns") : trans("universalSearch.groups.creators");
  const hits = entries.filter((e) => e.group === firstGroup).length;
  const total = isCreator
    ? (creatorData ? creatorData.total + creatorData.brands.length : 0)
    : brandData
      ? brandData.total + (brandData.named_left_out ?? []).filter((r) => r.name_match === "exact").length
        + namedPartial(brandData).length
      : (plainData?.total ?? 0);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      close();
      return;
    }
    if (!open) setOpen(true);
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!entries.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((i) => (i + step + entries.length) % entries.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const entry = entries[active];
      if (entry) entry.run(event.shiftKey);
      else if (searching) seeAll();
    }
  };

  const me = profiles.find((p) => p.role === role);
  // A brand's "+ 11 more · 3 left out (budget 2, followers 1)" under its top creators.
  const more = brandData ? Math.max(0, brandData.total - brandData.items.length) : 0;
  const moreLine = brandData && (more > 0 || brandData.left_out > 0)
    ? brandData.left_out > 0
      ? more > 0
        ? trans("universalSearch.moreCreators", { more, left: brandData.left_out, rules: ruleCounts(brandData.left_out_by_rule) })
        : trans("universalSearch.leftOutOnly", { left: brandData.left_out, rules: ruleCounts(brandData.left_out_by_rule) })
      : trans("universalSearch.moreCreatorsNoLeft", { more })
    : null;
  const creatorGroup = trans("universalSearch.groups.creators");

  return (
    <div className={mergeClassProp(styles.root, open && styles.rootOpen)}>
      {open && <div className={styles.backdrop} aria-hidden onMouseDown={close} />}
      <div className={styles.box}>
        <Search aria-hidden className={styles.icon} />
        <input
          ref={inputRef}
          id={SEARCH_INPUT_ID}
          className={styles.input}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKeyDown}
          placeholder={trans(isCreator ? "universalSearch.placeholderCreator" : "universalSearch.placeholder")}
          aria-label={trans("universalSearch.label")}
          role="combobox"
          aria-expanded={open}
          aria-controls="palette-list"
          aria-activedescendant={open && entries.length ? `palette-option-${active}` : undefined}
          autoComplete="off"
          maxLength={200}
        />
        <Kbd className={styles.kbd}>{trans("universalSearch.shortcut")}</Kbd>
      </div>

      {open && (
        <div className={styles.panel}>
          {searching && (
            <div className={styles.status}>
              <span>
                {isCreator
                  ? <>{trans("universalSearch.resultsFor", { count: loading ? "…" : total })} <strong className={styles.statusQuery}>{term}</strong></>
                  : <><strong className={styles.statusQuery}>{trans("universalSearch.creatorsCount", { count: loading ? "…" : total })}</strong> {trans("universalSearch.forQuery", { q: term })}</>}
              </span>
              {isCreator ? (
                <span>{trans("universalSearch.searchingAs", { role: trans("universalSearch.roles.CREATOR"), name: me?.display_name ?? "" })}</span>
              ) : (
                <label className={styles.rankedFor}>
                  {trans("universalSearch.rankedFor")}
                  <select
                    className={styles.campaignSelect}
                    value={rankedFor?.id ?? ""}
                    onChange={(event) => {
                      setCampaignId(event.target.value);
                      rememberSearchCampaign(event.target.value);
                    }}
                    disabled={live.length === 0}
                  >
                    {live.length === 0 && <option value="">{trans("universalSearch.noCampaign")}</option>}
                    {live.map((c) => (
                      <option key={c.id} value={c.id}>{c.title}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          )}

          <div className={styles.body}>
            {loading && hits === 0 && (
              <div className={styles.skeletons}>
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className={styles.skeletonRow} />
                ))}
              </div>
            )}
            {!loading && searching && hits === 0 && (
              <p className={styles.empty}>
                {error ? trans("universalSearch.unavailable") : trans("universalSearch.noResults", { q: term })}
              </p>
            )}
            {!searching && entries.length === 0 && <p className={styles.empty}>{trans("universalSearch.tooShort")}</p>}

            <ul id="palette-list" role="listbox" className={styles.list}>
              {entries.map((entry, i) => {
                const startsGroup = i === 0 || entries[i - 1]?.group !== entry.group;
                const endsCreators = entry.group === creatorGroup && entries[i + 1]?.group !== creatorGroup;
                return (
                  <li key={entry.id} role="presentation">
                    {startsGroup && <p className={styles.groupLabel}>{entry.group}</p>}
                    <div
                      id={`palette-option-${i}`}
                      role="option"
                      tabIndex={-1}
                      aria-selected={i === active}
                      className={mergeClassProp(styles.item, i === active && styles.itemActive)}
                      onMouseMove={() => setActive(i)}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={(event) => entry.run(event.shiftKey)}
                    >
                      {entry.lead ?? (entry.Icon && (
                        <span className={styles.itemIcon}>
                          <entry.Icon aria-hidden />
                        </span>
                      ))}
                      <span className={styles.itemText}>
                        <span className={styles.itemTitle}>{entry.title}</span>
                        {entry.hint && <span className={styles.itemHint}>{entry.hint}</span>}
                      </span>
                      {entry.right}
                      {i === active && (
                        <Kbd>
                          <CornerDownLeft aria-hidden />
                        </Kbd>
                      )}
                    </div>
                    {endsCreators && moreLine && <p className={styles.moreLine}>{moreLine}</p>}
                  </li>
                );
              })}
            </ul>
          </div>

          <div className={styles.footer}>
            <span className={styles.keys}>
              <Kbd><ArrowUp aria-hidden /></Kbd>
              <Kbd><ArrowDown aria-hidden /></Kbd>
              {trans("universalSearch.navigate")}
              <Kbd><CornerDownLeft aria-hidden /></Kbd>
              {trans("universalSearch.openKey")}
              <Kbd>{trans("universalSearch.escKey")}</Kbd>
              {trans("universalSearch.close")}
            </span>
            {searching ? (
              <button type="button" className={styles.seeAll} onMouseDown={(event) => event.preventDefault()} onClick={seeAll}>
                {isCreator || !brandData
                  ? trans("universalSearch.seeAll", { q: term })
                  // "See all" lists the ranked creators and every one found by name.
                  : trans("universalSearch.seeAllCreators", { count: brandData.total + (brandData.named_left_out?.length ?? 0) })}
                <ArrowRight className={common.iconSmall} aria-hidden />
              </button>
            ) : (
              <span className={styles.keys}>{trans("universalSearch.tooShort")}</span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
