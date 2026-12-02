import { BarChart3, Check, Search, Send, UserX } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Crumbs } from "@/features/matching/MatchParts";
import { bundleText, ordinal, ruleName } from "@/features/matching/format";
import { useShortlist } from "@/features/matching/useShortlist";
import { readSearchCampaign, rememberSearchCampaign } from "@/features/search/searchWords";
import { useApi } from "@/hooks/useApi";
import { Trans, trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { matchingService } from "@/services/Matching/matchingService";
import type { CreatorSearchRow, MatchPlatform, RecommendationRow, SearchSort } from "@/services/Matching/types";
import { searchService } from "@/services/Search/searchService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { DiscoverRow } from "../matching/CampaignRecommendationsPage";
import e01 from "../matching/CampaignRecommendationsPage.module.scss";
import { ShortlistPanel } from "../matching/ShortlistPanel";
import { BuiltCard } from "./CreatorSearchResults";
import styles from "./BrandSearchResults.module.scss";

const PAGE = 20;
const PLATFORMS: MatchPlatform[] = ["INSTAGRAM", "YOUTUBE", "BLUESKY"];

/** "close in meaning 0.84 · 'millet laddoo' in recent posts" / "word match". */
function reasonText(row: CreatorSearchRow): string {
  const meaning = row.search.semantic_similarity?.toFixed(2);
  if (row.search.matched_by === "both" && meaning) return trans("universalSearch.reasonBoth", { value: meaning });
  if (row.search.matched_by === "meaning" && meaning) return trans("universalSearch.reasonMeaning", { value: meaning });
  return trans("universalSearch.reasonWords");
}

/** A05b · Search results for a brand (v10): Discover narrowed by the brand's words. Search
 * decides who is listed; the campaign's must-haves and the two-way match decide the order, with
 * the same rows, scores and shortlist as E01. */
export function BrandSearchResults() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q")?.trim() ?? "";
  const sort = (params.get("sort") === "relevance" ? "relevance" : "match") as SearchSort;
  const platform = (params.get("platform") as MatchPlatform | null) ?? null;
  const verifiedOnly = params.get("verified") === "1";
  const hideFlagged = params.get("flagged") === "hide";
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);

  const mine = useApi(campaignService.listMine, { immediate: true });
  const live = useMemo(() => (mine.data ?? []).filter((c) => c.status === "PUBLISHED"), [mine.data]);
  const wanted = params.get("campaign") ?? readSearchCampaign();
  const campaign = live.find((c) => c.id === wanted) ?? live[0] ?? null;
  const campaignId = campaign?.id ?? "";

  const page = useApi(matchingService.searchCreators);
  const plain = useApi(searchService.search);
  const { execute } = page;
  const { execute: findPlain } = plain;
  const query = { q, sort, platform, verified_only: verifiedOnly, hide_flagged: hideFlagged, limit: PAGE, offset };
  const load = () => void execute(campaignId, query);
  useEffect(() => {
    if (q.length < 2 || !mine.data) return;
    if (campaignId) void execute(campaignId, { q, sort, platform, verified_only: verifiedOnly, hide_flagged: hideFlagged, limit: PAGE, offset });
    else void findPlain(q, "creator", offset);
  }, [execute, findPlain, mine.data, campaignId, q, sort, platform, verifiedOnly, hideFlagged, offset]);

  // The shortlist is the campaign's own (shared with E01 / E05).
  const shortlist = useShortlist(campaignId);
  const [selected, setSelected] = useState<Record<string, RecommendationRow>>({});
  useEffect(() => {
    const items = page.data?.items ?? [];
    setSelected((current) => {
      const next = { ...current };
      for (const row of items) if (shortlist.ids.includes(row.creator_id)) next[row.creator_id] = row;
      return next;
    });
  }, [page.data, shortlist.ids]);

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "offset") next.delete("offset");
    setParams(next);
  };

  if (q.length < 2) return <p className={common.mutedText}>{trans("universalSearch.start")}</p>;
  if (mine.error) return <ErrorScreen error={mine.error} />;
  if (!mine.data) return <PageLoader />;
  const crumbs = <Crumbs items={[{ label: trans("universalSearch.crumb") }, { label: `“${q}”` }]} />;

  // No live campaign yet: creators by relevance only, and a way to create one.
  if (!campaign) {
    return (
      <div className={e01.root}>
        {crumbs}
        <header className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("universalSearch.creatorsCount", { count: plain.data?.total ?? "…" })} {trans("universalSearch.forQuery", { q })}</h1>
          <p className={common.pageDescription}>{trans("universalSearch.pickCampaign")}</p>
        </header>
        <Link to={paths.dashboard.newCampaign.root} className={mergeClassProp(buttonVariants(), styles.fit)}>
          {trans("universalSearch.actions.newCampaign.label")}
        </Link>
        {plain.error && <ErrorScreen error={plain.error} />}
        {!plain.data && !plain.error && <PageLoader />}
        <Card className={e01.list}>
          {(plain.data?.items ?? []).map((hit) => (
            <p key={hit.id} className={styles.plainRow}>
              <strong>{hit.title}</strong>
              <span className={common.hint}>{hit.snippet.slice(0, 140)}</span>
            </p>
          ))}
        </Card>
      </div>
    );
  }

  if (page.error) return <ErrorScreen error={page.error} onRetry={load} />;
  if (!page.data || page.data.campaign?.id !== campaignId) return <PageLoader />;
  const data = page.data;
  const bundle = bundleText(data.campaign?.deliverables);
  const shortlisted = Object.values(selected).filter((row) => shortlist.has(row.creator_id));
  const leftRules = Object.entries(data.left_out_by_rule).sort((a, b) => b[1] - a[1]);
  const toggle = (row: RecommendationRow, on: boolean) => {
    shortlist.set(row.creator_id, on);
    setSelected((current) => {
      const next = { ...current };
      if (on) next[row.creator_id] = row;
      else delete next[row.creator_id];
      return next;
    });
  };
  const chip = (on: boolean, label: string, flip: () => void) => (
    <button type="button" aria-pressed={on} className={mergeClassProp(e01.chip, on && e01.chipOn)} onClick={flip}>
      {on && <Check aria-hidden className={common.iconSmall} />}
      {label}
    </button>
  );

  return (
    <div className={e01.root}>
      {crumbs}
      <header className={e01.header}>
        <div className={mergeClassProp(common.stackTight, styles.headerText)}>
          <h1 className={common.pageTitle}>{trans("universalSearch.brandResultsTitle", { count: data.total, q })}</h1>
          <p className={common.pageDescription}>
            <Trans
              k="universalSearch.brandResultsSubtitle"
              values={{
                campaign: campaign.title,
                matched: data.matched,
                left: data.left_out,
                strong: (text) => <strong>{text}</strong>,
                link: (text) => (
                  <Link className={e01.accentLink} to={paths.dashboard.campaignExclusions(campaignId)}>
                    {text}
                  </Link>
                ),
              }}
            />
          </p>
        </div>
        <div className={e01.headerActions}>
          {shortlist.ids.length > 0 ? (
            <Link to={paths.dashboard.campaignInvite(campaignId, shortlist.ids)} className={buttonVariants()}>
              <Send aria-hidden />
              {trans("matching.discover.invite", { count: shortlist.ids.length })}
            </Link>
          ) : (
            <Button disabled>
              <Send aria-hidden />
              {trans("matching.discover.invite", { count: 0 })}
            </Button>
          )}
        </div>
      </header>

      <Card className={e01.toolbar}>
        <CardContent className={e01.toolbarRow}>
          <Select
            value={campaignId}
            onValueChange={(value) => {
              rememberSearchCampaign(value);
              setParam("campaign", value);
            }}
          >
            <SelectTrigger className={e01.select} aria-label={trans("universalSearch.rankedFor")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {live.map((c) => (
                <SelectItem key={c.id} value={c.id}>{c.title}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={sort} onValueChange={(value) => setParam("sort", value === "match" ? null : value)}>
            <SelectTrigger className={e01.select} aria-label={trans("matching.opps.sort")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="match">{trans("universalSearch.sortBest")}</SelectItem>
              <SelectItem value="relevance">{trans("universalSearch.sortRelevance")}</SelectItem>
            </SelectContent>
          </Select>
          <div className={e01.chips} role="group" aria-label={trans("matching.recommendations.platformLabel")}>
            {PLATFORMS.map((value) =>
              <span key={value}>{chip(platform === value, trans(`matching.discover.platformNames.${value}`), () => setParam("platform", platform === value ? null : value))}</span>,
            )}
            {chip(verifiedOnly, trans("matching.discover.verifiedOnly"), () => setParam("verified", verifiedOnly ? null : "1"))}
            {chip(hideFlagged, trans("matching.discover.hideFlagged"), () => setParam("flagged", hideFlagged ? null : "hide"))}
          </div>
          <span className={styles.same}>{trans("universalSearch.sameScores")}</span>
        </CardContent>
      </Card>

      {/* Searched by name but left out by a must-have: named, with the rule, never hidden. */}
      {(data.named_left_out?.length ?? 0) > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>{trans("universalSearch.namedLeftOutTitle")}</CardTitle>
          </CardHeader>
          {data.named_left_out?.map((r) => (
            <div key={r.creator_id} className={styles.leftOutRow}>
              <div className={styles.leftOutText}>
                <strong>{r.creator_name ?? "—"}</strong>
                {r.reasons.length ? (
                  r.reasons.map((x) => (
                    <span key={x.rule} className={common.hint}>
                      <strong>{ruleName(x.rule)}</strong>{x.detail ? `: ${x.detail}` : ""}
                    </span>
                  ))
                ) : (
                  <span className={common.hint}>{trans("universalSearch.leftOutNoRule")}</span>
                )}
              </div>
              <Link
                to={paths.dashboard.campaignCreator(campaignId, r.creator_id)}
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                {trans("universalSearch.openProfile")}
              </Link>
            </div>
          ))}
        </Card>
      )}

      <div className={e01.layout}>
        <Card className={e01.list}>
          <div className={e01.listHead} aria-hidden>
            <span />
            <span>#</span>
            <span>{trans("matching.discover.columns.creator")}</span>
            <span>{trans("matching.discover.columns.bundle")}</span>
            <span>{trans("matching.discover.columns.fit")}</span>
            <span className={e01.right}>{trans("matching.discover.columns.match")}</span>
          </div>
          {data.items.length === 0 && (
            <p className={e01.empty}>
              {data.matched > 0 ? trans("universalSearch.nobodyPasses", { count: data.matched, q }) : trans("universalSearch.noCreators", { q })}
            </p>
          )}
          {data.items.map((row) => (
            <DiscoverRow
              key={row.creator_id}
              campaignId={campaignId}
              row={row}
              selected={shortlist.has(row.creator_id)}
              onToggle={(on) => toggle(row, on)}
              bundle={bundle}
              whyLabel={row.rank != null
                ? trans("universalSearch.whyDiscoverRank", { rank: ordinal(row.rank) })
                : trans("universalSearch.whyThisCreator")}
            >
              <p className={styles.matchLine}>
                <Badge variant="secondary" className={styles.matchChip}>
                  <Search aria-hidden />
                  {trans("universalSearch.matchedChip", { q })}
                </Badge>
                <span>{reasonText(row)}</span>
              </p>
            </DiscoverRow>
          ))}
          <footer className={e01.pager}>
            <span className={common.hint}>
              {trans("universalSearch.showing", {
                shown: Math.min(offset + data.items.length, data.total),
                total: data.total,
                selected: shortlisted.length,
              })}
            </span>
            <span className={common.row}>
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setParam("offset", String(Math.max(0, offset - PAGE)))}>
                {trans("matching.discover.previous")}
              </Button>
              <Button variant="outline" size="sm" disabled={offset + PAGE >= data.total} onClick={() => setParam("offset", String(offset + PAGE))}>
                {trans("matching.discover.next")}
              </Button>
            </span>
          </footer>
        </Card>

        <aside className={e01.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <BarChart3 aria-hidden className={common.iconMuted} />
                {trans("universalSearch.numbersTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={e01.facts}>
              <dl className={e01.factList}>
                <div className={e01.fact}>
                  <dt>{trans("universalSearch.matched")}</dt>
                  <dd>{trans("universalSearch.matchedValue", { count: data.matched, q })}</dd>
                </div>
                <div className={e01.fact}>
                  <dt>{trans("universalSearch.passed")}</dt>
                  <dd>{trans("universalSearch.passedValue", { count: data.passed })}</dd>
                </div>
                <div className={e01.fact}>
                  <dt>{trans("universalSearch.leftOut")}</dt>
                  <dd>
                    {data.left_out}
                    {leftRules.length > 0 && ` · ${leftRules.map(([rule, n]) => `${ruleName(rule).toLowerCase()} ${n}`).join(", ")}`}
                  </dd>
                </div>
              </dl>
              <Link to={paths.dashboard.campaignExclusions(campaignId)} className={buttonVariants({ variant: "outline", size: "sm" })}>
                <UserX aria-hidden />
                {trans("universalSearch.seeLeftOut", { count: data.left_out })}
              </Link>
            </CardContent>
          </Card>

          <ShortlistPanel campaignId={campaignId} rows={shortlisted} invite={shortlist.ids} />
          <p className={common.hint}>{trans("universalSearch.shortlistShared")}</p>

          <BuiltCard prefix="brand" />
        </aside>
      </div>
    </div>
  );
}
