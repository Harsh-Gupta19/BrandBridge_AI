import {
  ArrowRight,
  BadgeCheck,
  ChartNoAxesColumn,
  Check,
  ChevronLeft,
  ChevronRight,
  Download,
  Fingerprint,
  Flag,
  Scale,
  Search,
  Send,
  Sparkles,
  UserRoundX,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { RecommendationItem, Recommendations } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { downloadCsv } from "@/utils/downloadCsv";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "./Breadcrumb";
import { DualScore, MatchBadge } from "./DualScore";
import styles from "./CampaignRecommendationsPage.module.scss";
import {
  bundleLabel,
  compactNumber,
  initials,
  ordinal,
  percent,
  platformLabel,
  shortDate,
} from "./format";
import { useShortlist } from "./useShortlist";

const TOP_K = 75;
const PAGE_SIZE = 10;
const BUDGET_TOP = 20;
type Sort = "match" | "followers" | "price";

function evidenceNumber(item: RecommendationItem, label: string): number | null {
  const row = item.evidence.find((e) => e.label === label);
  return row?.value_numeric ?? null;
}

/** The price the list compares with the cap: the card total, else the cheapest matching rate. */
function price(item: RecommendationItem): number | null {
  return item.creator.bundle_total ?? item.creator.quote ?? null;
}

// E01 · Discover: the ranked list, each row with why it fits, its price against the cap, any
// warning and how well the deal suits each side; the numbers behind the list on the right.
export function CampaignRecommendationsPage() {
  const { id = "" } = useParams();
  const { navigateTo } = useAppNavigate();
  const campaign = useApi((signal) => campaignService.get(signal, id), { immediate: true });
  const ranking = useApi((signal) => recommendationService.get(signal, id, TOP_K), {
    immediate: true,
  });
  const generate = useApi((signal) => recommendationService.generate(signal, id, TOP_K), {
    onSuccess: () => void ranking.execute(),
  });
  const shortlist = useShortlist(id);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("match");
  const [hiddenPlatforms, setHiddenPlatforms] = useState<Set<string>>(new Set());
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [hideFlagged, setHideFlagged] = useState(false);
  const [fair, setFair] = useState(true);
  const [page, setPage] = useState(0);

  const data: Recommendations | undefined = ranking.data;
  const items = useMemo(() => data?.items ?? [], [data]);
  const cap = campaign.data?.requirements.max_rate_inr ?? null;
  const budget = campaign.data?.budget_max ?? null;
  const deliverables = bundleLabel(campaign.data?.requirements.content_types ?? []);
  const platforms = useMemo(
    () => Array.from(new Set(items.flatMap((i) => i.creator.platforms))).sort(),
    [items],
  );
  const hasRerank = items.some((i) => i.scores.reranked !== null);
  const fairOn = fair && hasRerank;
  // Where each creator would sit on relevance alone (the fairness re-rank moves some up).
  const relevanceRank = useMemo(() => {
    const order = [...items].sort(
      (a, b) => (b.scores.reciprocal ?? 0) - (a.scores.reciprocal ?? 0),
    );
    return new Map(order.map((i, index) => [i.creator.id, index + 1]));
  }, [items]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = items.filter((i) => {
      if (q && !`${i.creator.display_name} ${i.creator.city ?? ""}`.toLowerCase().includes(q))
        return false;
      if (hiddenPlatforms.size && !i.creator.platforms.some((p) => !hiddenPlatforms.has(p)))
        return false;
      if (verifiedOnly && !i.creator.verified) return false;
      if (hideFlagged && i.eligibility_status !== "PASS") return false;
      return true;
    });
    const key = (i: RecommendationItem) => {
      if (sort === "followers") return -(i.creator.followers ?? 0);
      if (sort === "price") return price(i) ?? Number.POSITIVE_INFINITY;
      return fairOn || !hasRerank
        ? (i.rank ?? Number.POSITIVE_INFINITY)
        : (relevanceRank.get(i.creator.id) ?? Number.POSITIVE_INFINITY);
    };
    return [...filtered].sort((a, b) => key(a) - key(b));
  }, [items, query, hiddenPlatforms, verifiedOnly, hideFlagged, sort, fairOn, hasRerank, relevanceRank]);

  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const visible = rows.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);
  const filtering =
    query.trim() !== "" || hiddenPlatforms.size > 0 || verifiedOnly || hideFlagged;
  const clearFilters = () => {
    setQuery("");
    setHiddenPlatforms(new Set());
    setVerifiedOnly(false);
    setHideFlagged(false);
    setPage(0);
  };
  /** Any filter or sort change starts again from the first page. */
  const change = (apply: () => void) => {
    apply();
    setPage(0);
  };

  const chosen = items.filter((i) => shortlist.has(i.creator.id));
  const chosenPriced = chosen.filter((i) => price(i) !== null);
  const chosenTotal = chosenPriced.reduce((sum, i) => sum + (price(i) ?? 0), 0);
  const topPriced = items.slice(0, BUDGET_TOP).filter((i) => i.creator.bundle_total != null);
  const topTotal = topPriced.reduce((sum, i) => sum + (i.creator.bundle_total ?? 0), 0);
  const inviteSelected = () =>
    navigateTo(
      paths.dashboard.campaignInvite(
        id,
        chosen.map((i) => i.creator.id),
      ),
    );

  const exportCsv = () => {
    if (!data) return;
    downloadCsv(
      `ranked-${id}.csv`,
      [
        "rank",
        "creator",
        "city",
        "match",
        "for_you",
        "for_them",
        "card_total",
        "cheapest_rate",
        "status",
      ],
      data.items.map((i) => [
        i.rank,
        i.creator.display_name,
        i.creator.city ?? "",
        percent(i.scores.reciprocal),
        percent(i.scores.brand_side),
        percent(i.scores.creator_side),
        i.creator.bundle_total ?? "",
        i.creator.quote ?? "",
        i.eligibility_status,
      ]),
    );
  };

  const notReady = ranking.errorResponse?.status === 409;
  if (ranking.error && !notReady)
    return <ErrorScreen error={ranking.error} onRetry={() => void ranking.execute()} />;
  const p = data?.pipeline;
  const scoring = generate.isLoading || Boolean(campaign.data?.discovery_running);

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[
          { label: trans("nav.campaigns"), to: paths.dashboard.campaigns },
          { label: campaign.data?.title ?? "…", to: paths.dashboard.campaignDetail(id) },
          { label: trans("discovery.list.crumb") },
        ]}
      />
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>
            {items.length
              ? trans("discovery.list.title", { count: p?.scored ?? items.length })
              : trans("discovery.list.titleEmpty")}
          </h1>
          <p className={common.pageDescription}>
            {p && items.length ? (
              <>
                {trans("discovery.list.reach", { count: p.eligible + p.excluded })}{" "}
                {trans("discovery.list.leftOutLine", { count: p.excluded })}{" "}
                <Link to={paths.dashboard.campaignExclusions(id)} className={common.link}>
                  {trans("discovery.list.seeWhy")}
                </Link>
                {data?.generated_at
                  ? ` · ${trans("discovery.list.updated", { when: shortDate(data.generated_at) })}`
                  : ""}
              </>
            ) : (
              trans("discovery.list.description")
            )}
          </p>
        </div>
        <div className={common.rowWrap}>
          <Button type="button" variant="outline" onClick={exportCsv} disabled={!items.length}>
            <Download data-icon="inline-start" />
            {trans("discovery.list.export")}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => void generate.execute()}
            disabled={scoring || notReady}
          >
            {generate.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Sparkles data-icon="inline-start" />
            )}
            {items.length ? trans("discovery.list.regenerate") : trans("discovery.list.generate")}
          </Button>
          <Button type="button" onClick={inviteSelected} disabled={chosen.length === 0}>
            <Send data-icon="inline-start" />
            {trans("discovery.list.inviteSelected", { count: chosen.length })}
          </Button>
        </div>
      </header>

      {generate.error ? (
        <Alert variant="destructive">
          <AlertTitle>{trans("discovery.list.generateFailed")}</AlertTitle>
          <AlertDescription>{generate.error.message}</AlertDescription>
        </Alert>
      ) : null}
      {scoring ? (
        <Alert className={common.calloutMuted}>
          <Spinner aria-hidden />
          <AlertDescription>{trans("discovery.list.scoring")}</AlertDescription>
        </Alert>
      ) : null}

      {items.length ? (
        <div className={styles.filters}>
          <InputGroup className={styles.search}>
            <InputGroupAddon>
              <Search aria-hidden />
            </InputGroupAddon>
            <InputGroupInput
              value={query}
              onChange={(e) => change(() => setQuery(e.target.value))}
              placeholder={trans("discovery.list.searchPlaceholder")}
              aria-label={trans("discovery.list.searchPlaceholder")}
            />
          </InputGroup>
          <select
            className={styles.sort}
            value={sort}
            onChange={(e) => change(() => setSort(e.target.value as Sort))}
            aria-label={trans("discovery.list.sort.label")}
          >
            <option value="match">{trans("discovery.list.sort.match")}</option>
            <option value="followers">{trans("discovery.list.sort.followers")}</option>
            <option value="price">{trans("discovery.list.sort.price")}</option>
          </select>
          <span className={styles.divider} aria-hidden />
          {platforms.map((pl) => {
            const on = !hiddenPlatforms.has(pl);
            return (
              <Button
                key={pl}
                type="button"
                size="sm"
                className={styles.chip}
                variant={on ? "default" : "outline"}
                aria-pressed={on}
                onClick={() =>
                  change(() =>
                    setHiddenPlatforms((prev) => {
                      const next = new Set(prev);
                      if (next.has(pl)) next.delete(pl);
                      else next.add(pl);
                      return next;
                    }),
                  )
                }
              >
                {on ? <Check data-icon="inline-start" /> : null}
                {platformLabel(pl)}
              </Button>
            );
          })}
          <Button
            type="button"
            size="sm"
            className={styles.chip}
            variant={verifiedOnly ? "default" : "outline"}
            aria-pressed={verifiedOnly}
            onClick={() => change(() => setVerifiedOnly((v) => !v))}
          >
            {verifiedOnly ? <Check data-icon="inline-start" /> : null}
            {trans("discovery.list.verifiedOnly")}
          </Button>
          <Button
            type="button"
            size="sm"
            className={styles.chip}
            variant={hideFlagged ? "default" : "outline"}
            aria-pressed={hideFlagged}
            onClick={() => change(() => setHideFlagged((v) => !v))}
          >
            {hideFlagged ? <Check data-icon="inline-start" /> : null}
            {trans("discovery.list.hideFlagged")}
          </Button>
          <label className={styles.fairness}>
            <span className={styles.fairnessText}>
              <span>{trans("discovery.list.fairness")}</span>
              {!hasRerank ? (
                <span className={common.hint}>{trans("discovery.list.fairnessOff")}</span>
              ) : null}
            </span>
            <Switch
              checked={fairOn}
              onCheckedChange={(v) => change(() => setFair(v))}
              disabled={!hasRerank}
            />
          </label>
        </div>
      ) : null}

      <div className={styles.columns}>
        <Card className={styles.tableCard}>
          <CardContent className={styles.tableBody}>
            {(ranking.isLoading && !data) || (scoring && !items.length) ? (
              <div className={styles.skeletons}>
                <Skeleton className={styles.skeletonRow} />
                <Skeleton className={styles.skeletonRow} />
                <Skeleton className={styles.skeletonRow} />
                <Skeleton className={styles.skeletonRow} />
              </div>
            ) : notReady ? (
              <Empty>
                <EmptyHeader>
                  <EmptyTitle>{trans("discovery.list.notReadyTitle")}</EmptyTitle>
                  <EmptyDescription>{trans("discovery.list.publishFirst")}</EmptyDescription>
                </EmptyHeader>
                <EmptyContent>
                  <Link to={paths.dashboard.newCampaign.review(id)} className={buttonVariants()}>
                    {trans("discovery.list.backToBrief")}
                  </Link>
                </EmptyContent>
              </Empty>
            ) : !items.length ? (
              <Empty>
                <EmptyHeader>
                  <EmptyTitle>{trans("discovery.list.titleEmpty")}</EmptyTitle>
                  <EmptyDescription>{trans("discovery.list.emptyBody")}</EmptyDescription>
                </EmptyHeader>
                <EmptyContent>
                  <Button
                    type="button"
                    onClick={() => void generate.execute()}
                    disabled={scoring}
                  >
                    <Sparkles data-icon="inline-start" />
                    {trans("discovery.list.generate")}
                  </Button>
                </EmptyContent>
              </Empty>
            ) : (
              <>
                <div className={styles.head}>
                  <span />
                  <span>#</span>
                  <span className={styles.headCreator}>
                    {trans("discovery.list.columns.creator")}
                  </span>
                  <span>{trans("discovery.list.columns.bundle")}</span>
                  <span>{trans("discovery.list.columns.fit")}</span>
                  <span className={styles.right}>{trans("discovery.list.columns.match")}</span>
                </div>
                {visible.length ? (
                  <ul className={styles.list}>
                    {visible.map((item) => {
                      const relevance = relevanceRank.get(item.creator.id) ?? null;
                      const shownRank = fairOn || !hasRerank ? item.rank : relevance;
                      return (
                        <RankedRow
                          key={item.match_score_id}
                          campaignId={id}
                          item={item}
                          rank={shownRank}
                          cap={cap}
                          deliverables={deliverables}
                          movedUpFrom={
                            fairOn &&
                            item.rank !== null &&
                            relevance !== null &&
                            item.rank < relevance
                              ? relevance
                              : null
                          }
                          selected={shortlist.has(item.creator.id)}
                          onToggle={() => shortlist.toggle(item.creator.id)}
                        />
                      );
                    })}
                  </ul>
                ) : (
                  <Empty>
                    <EmptyHeader>
                      <EmptyDescription>{trans("discovery.list.noMatches")}</EmptyDescription>
                    </EmptyHeader>
                    <EmptyContent>
                      <Button type="button" variant="outline" onClick={clearFilters}>
                        {trans("discovery.list.clearFilters")}
                      </Button>
                    </EmptyContent>
                  </Empty>
                )}
                <div className={styles.footer}>
                  <span>
                    {trans("discovery.list.showing", {
                      from: rows.length ? current * PAGE_SIZE + 1 : 0,
                      to: current * PAGE_SIZE + visible.length,
                      total: rows.length,
                      selected: chosen.length,
                    })}
                    {filtering ? (
                      <>
                        {" · "}
                        <button type="button" className={common.link} onClick={clearFilters}>
                          {trans("discovery.list.clearFilters")}
                        </button>
                      </>
                    ) : null}
                  </span>
                  <span className={common.row}>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={current === 0}
                      onClick={() => setPage(current - 1)}
                    >
                      <ChevronLeft data-icon="inline-start" />
                      {trans("discovery.list.previous")}
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={current >= pages - 1}
                      onClick={() => setPage(current + 1)}
                    >
                      {trans("discovery.list.next")}
                      <ChevronRight data-icon="inline-end" />
                    </Button>
                  </span>
                </div>
              </>
            )}
          </CardContent>
        </Card>

        <aside className={styles.side}>
          {p && items.length ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <ChartNoAxesColumn className={common.iconMuted} aria-hidden />
                  {trans("discovery.list.numbersTitle")}
                </CardTitle>
              </CardHeader>
              <CardContent>
                <dl className={styles.numbers}>
                  <Fact
                    label={trans("discovery.list.numbers.reach")}
                    value={trans("discovery.list.numbers.reachValue", {
                      count: p.eligible + p.excluded,
                    })}
                  />
                  <Fact
                    label={trans("discovery.list.numbers.passed")}
                    value={trans("discovery.list.numbers.passedValue", {
                      passed: p.eligible,
                      ranked: p.scored,
                    })}
                  />
                  <Fact
                    label={trans("discovery.list.numbers.budget")}
                    value={
                      !budget
                        ? trans("discovery.list.numbers.noBudget")
                        : topPriced.length
                          ? trans("discovery.list.numbers.budgetValue", {
                              n: topPriced.length,
                              top: formatCurrency(topTotal),
                              budget: formatCurrency(budget),
                            })
                          : trans("discovery.list.budgetUnknown", {
                              budget: formatCurrency(budget),
                            })
                    }
                  />
                </dl>
                <Link
                  to={paths.dashboard.campaignExclusions(id)}
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  <UserRoundX data-icon="inline-start" />
                  {trans("discovery.list.seeLeftOut", { count: p.excluded })}
                </Link>
              </CardContent>
            </Card>
          ) : null}

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={styles.shortlistTitle}>
                {trans("discovery.list.shortlistTitle")}
                <Badge variant={chosen.length ? "default" : "secondary"}>
                  {trans("discovery.list.selectedCount", { count: chosen.length })}
                </Badge>
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stack}>
              {chosen.length ? (
                <ul className={styles.shortlist}>
                  {chosen.map((i) => (
                    <li key={i.creator.id} className={styles.shortlistRow}>
                      <span className={styles.avatar} aria-hidden>
                        {initials(i.creator.display_name)}
                      </span>
                      <span className={common.textColumn}>
                        <Link
                          to={paths.dashboard.creatorDetailFor(i.creator.id, id)}
                          className={styles.name}
                        >
                          {i.creator.display_name}
                        </Link>
                        <span className={common.hint}>
                          {trans("discovery.list.rankMatch", {
                            rank: i.rank ?? "—",
                            match: percent(i.scores.reciprocal),
                          })}
                        </span>
                      </span>
                      <span className={common.numeric}>
                        {price(i) !== null ? formatCurrency(price(i) ?? 0) : "—"}
                      </span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        aria-label={trans("discovery.list.removeFromShortlist", {
                          name: i.creator.display_name,
                        })}
                        onClick={() => shortlist.toggle(i.creator.id)}
                      >
                        <X />
                      </Button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={common.hint}>{trans("discovery.list.shortlistEmpty")}</p>
              )}
              {chosenPriced.length ? (
                <p className={styles.total}>
                  <span>{trans("discovery.list.totalAtCard")}</span>
                  <span className={common.numeric}>{formatCurrency(chosenTotal)}</span>
                </p>
              ) : null}
              {chosenPriced.length && budget ? (
                <p className={common.hint}>
                  {trans("discovery.list.shareOfBudget", {
                    share: Math.round((chosenTotal / budget) * 100),
                    budget: formatCurrency(budget),
                  })}
                </p>
              ) : null}
              <Button type="button" onClick={inviteSelected} disabled={chosen.length === 0}>
                <Send data-icon="inline-start" />
                {trans("discovery.list.inviteSelected", { count: chosen.length })}
              </Button>
            </CardContent>
          </Card>

          {p && items.length ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <Fingerprint className={common.iconMuted} aria-hidden />
                  {trans("discovery.list.savedTitle")}
                  <Badge variant="secondary">
                    {trans("discovery.list.savedAll", { count: p.scored })}
                  </Badge>
                </CardTitle>
              </CardHeader>
              <CardContent className={common.stackSmall}>
                <p className={common.mutedText}>{trans("discovery.list.savedBody")}</p>
                <p className={styles.versions}>
                  {p.feature_version} · {p.model_version} · {p.rule_version}
                  <br />
                  {p.representation_version} · {p.campaign_representation_version}
                  <br />
                  {trans("discovery.pipeline.profile")}: {p.scoring_profile} ·{" "}
                  {trans("discovery.pipeline.rerank")}:{" "}
                  {p.rerank_applied
                    ? trans("discovery.pipeline.yes")
                    : trans("discovery.pipeline.no")}
                </p>
                <Link
                  to={paths.dashboard.campaignApproval(id)}
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  {trans("discovery.list.workflow")}
                  <ArrowRight data-icon="inline-end" />
                </Link>
              </CardContent>
            </Card>
          ) : null}
        </aside>
      </div>
    </section>
  );
}

function RankedRow({
  campaignId,
  item,
  rank,
  cap,
  deliverables,
  movedUpFrom,
  selected,
  onToggle,
}: {
  campaignId: string;
  item: RecommendationItem;
  /** The place shown: the stored rank, or the relevance-only place with fairness off. */
  rank: number | null;
  cap: number | null;
  deliverables: string;
  /** Set when the fairness re-rank lifted this creator: their place on relevance alone. */
  movedUpFrom: number | null;
  selected: boolean;
  onToggle: () => void;
}) {
  const c = item.creator;
  // The profile behind a stored row can be withdrawn after scoring: the row stays, greyed.
  const unlisted = !c.display_name;
  const name = c.display_name || trans("discovery.list.unlistedName");
  const engagement = evidenceNumber(item, "engagement_rate");
  const warnings = item.evidence.filter((e) => e.kind === "WARNING");
  const flagged = item.eligibility_status !== "PASS";
  const flagCount = warnings.length || 1;
  const total = c.bundle_total ?? null;
  const gap = total !== null && cap !== null ? cap - total : null;
  const whyLabel = rank
    ? trans("discovery.list.whyRanked", { rank: ordinal(rank) })
    : trans("creatorView.whyThis");
  const why = unlisted ? null : (
    <Link to={paths.dashboard.campaignWhyCreator(campaignId, c.id)} className={styles.whyLink}>
      {whyLabel}
      <ArrowRight className={common.iconSmall} aria-hidden />
    </Link>
  );
  return (
    <li
      className={mergeClassProp(
        styles.row,
        selected && styles.rowSelected,
        unlisted && styles.rowUnlisted,
      )}
    >
      <span className={styles.check}>
        <Checkbox
          checked={selected}
          onCheckedChange={onToggle}
          disabled={unlisted && !selected}
          aria-label={trans("discovery.list.select", { name })}
        />
      </span>
      <span className={styles.rank}>{rank ?? "—"}</span>
      <span className={styles.avatar} aria-hidden>
        {initials(name)}
      </span>
      <div className={styles.creator}>
        <span className={styles.nameLine}>
          {unlisted ? (
            <span className={styles.name}>{name}</span>
          ) : (
            <Link to={paths.dashboard.creatorDetailFor(c.id, campaignId)} className={styles.name}>
              {name}
            </Link>
          )}
          {unlisted ? (
            <Badge variant="outline">{trans("discovery.list.unlisted")}</Badge>
          ) : c.verified ? (
            <Badge className={common.badgeSuccess}>
              <BadgeCheck aria-hidden />
              {trans("discovery.list.verified")}
            </Badge>
          ) : null}
          {flagged ? (
            <Badge className={common.badgeWarning}>
              <Flag aria-hidden />
              {flagCount === 1
                ? trans("discovery.list.flags", { count: 1 })
                : trans("discovery.list.flagsMany", { count: flagCount })}
            </Badge>
          ) : null}
        </span>
        <span className={common.hint}>
          {[c.city, c.languages.join(", ").toUpperCase(), c.platforms.map(platformLabel).join(", ")]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </div>
      <div className={styles.bundle}>
        <span className={styles.price}>
          {total !== null
            ? formatCurrency(total)
            : c.quote !== null
              ? trans("discovery.list.fromRate", { amount: formatCurrency(c.quote) })
              : "—"}
        </span>
        {total !== null && deliverables ? (
          <span className={common.hint}>{deliverables}</span>
        ) : null}
        <span className={mergeClassProp(common.hint, gap !== null && gap < 0 && styles.overCap)}>
          {total === null
            ? c.quote !== null
              ? trans("discovery.list.partialCard")
              : trans("discovery.list.noCardRate")
            : gap === null
              ? trans("discovery.list.cardRate")
              : gap === 0
                ? trans("discovery.list.exactlyCap")
                : gap > 0
                  ? trans("discovery.list.underCap", { amount: formatCurrency(gap) })
                  : trans("discovery.list.overCap", { amount: formatCurrency(-gap) })}
        </span>
      </div>
      <div className={styles.fit}>
        <DualScore
          brand={item.scores.brand_side}
          creator={item.scores.creator_side}
          brandLabel={trans("discovery.dual.forYou")}
          creatorLabel={trans("discovery.dual.forThem")}
        />
      </div>
      <div className={styles.right}>
        <MatchBadge value={item.scores.reciprocal} />
      </div>

      <div className={styles.details}>
        <p className={styles.evidence}>
          {[
            c.headline,
            c.followers !== null
              ? trans("discovery.list.followersLine", { n: compactNumber(c.followers) })
              : null,
            engagement !== null
              ? c.as_of
                ? trans("discovery.list.engagementAsOf", {
                    v: (engagement * 100).toFixed(1),
                    when: shortDate(c.as_of),
                  })
                : trans("discovery.list.engagementLine", { v: (engagement * 100).toFixed(1) })
              : null,
            c.categories.slice(0, 3).join(", "),
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {movedUpFrom !== null ? (
          <p className={styles.fairNote}>
            <Scale className={common.iconMuted} aria-hidden />
            <span>{trans("discovery.list.movedUp", { rank: ordinal(movedUpFrom) })}</span>
          </p>
        ) : null}
        {flagged ? (
          <div className={styles.flagNote}>
            <Flag className={common.iconWarning} aria-hidden />
            <span className={styles.flagText}>
              {warnings[0]?.value_text ?? trans("discovery.list.reviewNote")}{" "}
              {trans("discovery.list.flagsRatherThanExcludes")}
            </span>
            {why}
          </div>
        ) : (
          why
        )}
      </div>
    </li>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className={styles.fact}>
      <dt className={common.eyebrow}>{label}</dt>
      <dd className={styles.factValue}>{value}</dd>
    </div>
  );
}

export { CampaignRecommendationsPage as Component };
