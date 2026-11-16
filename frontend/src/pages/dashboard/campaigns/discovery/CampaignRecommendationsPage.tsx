import { Download, Scale, Send, Sparkles, UserRoundX } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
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
import { compactNumber, initials, percent } from "./format";

const TOP_K = 75;
type Sort = "match" | "followers" | "price";

function evidenceNumber(item: RecommendationItem, label: string): number | null {
  const row = item.evidence.find((e) => e.label === label);
  return row?.value_numeric ?? null;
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
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("match");
  const [platform, setPlatform] = useState<string | null>(null);
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [hideFlagged, setHideFlagged] = useState(false);
  const [fair, setFair] = useState(true);

  const data: Recommendations | undefined = ranking.data;
  const cap = campaign.data?.requirements.max_rate_inr ?? null;
  const budget = campaign.data?.budget_max ?? null;
  const platforms = useMemo(
    () => Array.from(new Set((data?.items ?? []).flatMap((i) => i.creator.platforms))).sort(),
    [data],
  );
  const hasRerank = (data?.items ?? []).some((i) => i.scores.reranked !== null);

  const rows = useMemo(() => {
    const items = (data?.items ?? []).filter((i) => {
      const q = query.trim().toLowerCase();
      if (q && !`${i.creator.display_name} ${i.creator.city ?? ""}`.toLowerCase().includes(q))
        return false;
      if (platform && !i.creator.platforms.includes(platform)) return false;
      if (verifiedOnly && !i.creator.verified) return false;
      if (hideFlagged && i.eligibility_status !== "PASS") return false;
      return true;
    });
    const key = (i: RecommendationItem) => {
      if (sort === "followers") return -(i.creator.followers ?? 0);
      if (sort === "price") return i.creator.quote ?? Number.POSITIVE_INFINITY;
      const relevance = i.scores.reciprocal ?? 0;
      return -(fair && hasRerank ? (i.scores.reranked ?? relevance) : relevance);
    };
    return [...items].sort((a, b) => key(a) - key(b));
  }, [data, query, platform, verifiedOnly, hideFlagged, sort, fair, hasRerank]);

  const toggle = (creatorId: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(creatorId)) next.delete(creatorId);
      else next.add(creatorId);
      return next;
    });
  const chosen = (data?.items ?? []).filter((i) => selected.has(i.creator.id));
  const chosenTotal = chosen.reduce((sum, i) => sum + (i.creator.quote ?? 0), 0);
  const top20 = (data?.items ?? []).slice(0, 20).reduce((s, i) => s + (i.creator.quote ?? 0), 0);
  const inviteSelected = () => navigateTo(paths.dashboard.campaignInvite(id, [...selected]));

  const exportCsv = () => {
    if (!data) return;
    downloadCsv(
      `ranked-${id}.csv`,
      ["rank", "creator", "city", "match", "for_you", "for_them", "quote", "status"],
      data.items.map((i) => [
        i.rank,
        i.creator.display_name,
        i.creator.city ?? "",
        percent(i.scores.reciprocal),
        percent(i.scores.brand_side),
        percent(i.scores.creator_side),
        i.creator.quote ?? "",
        i.eligibility_status,
      ]),
    );
  };

  const notReady = ranking.errorResponse?.status === 409;
  if (ranking.error && !notReady)
    return <ErrorScreen error={ranking.error} onRetry={() => void ranking.execute()} />;
  const p = data?.pipeline;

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
            {data?.items.length
              ? trans("discovery.list.title", { count: data.pipeline.scored })
              : trans("discovery.list.titleEmpty")}
          </h1>
          <p className={common.pageDescription}>
            {p ? (
              <>
                {trans("discovery.list.reach", { count: p.eligible + p.excluded })}{" "}
                {trans("discovery.list.leftOutLine", { count: p.excluded })}{" "}
                <Link to={paths.dashboard.campaignExclusions(id)} className={common.link}>
                  {trans("discovery.list.seeWhy")}
                </Link>
                {data?.generated_at
                  ? ` · ${trans("discovery.list.updated", { when: new Date(data.generated_at).toLocaleDateString() })}`
                  : ""}
              </>
            ) : (
              trans("discovery.list.description")
            )}
          </p>
        </div>
        <div className={common.rowWrap}>
          <Button
            type="button"
            variant="outline"
            onClick={exportCsv}
            disabled={!data?.items.length}
          >
            <Download data-icon="inline-start" />
            {trans("discovery.list.export")}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => void generate.execute()}
            disabled={generate.isLoading}
          >
            {generate.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Sparkles data-icon="inline-start" />
            )}
            {data?.items.length
              ? trans("discovery.list.regenerate")
              : trans("discovery.list.generate")}
          </Button>
          <Button type="button" onClick={inviteSelected} disabled={selected.size === 0}>
            <Send data-icon="inline-start" />
            {trans("discovery.list.inviteSelected", { count: selected.size })}
          </Button>
        </div>
      </header>

      {generate.error ? (
        <Alert variant="destructive">
          <AlertTitle>{trans("discovery.list.generateFailed")}</AlertTitle>
          <AlertDescription>{generate.error.message}</AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.filters}>
        <Input
          className={styles.search}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={trans("discovery.list.searchPlaceholder")}
          aria-label={trans("discovery.list.searchPlaceholder")}
        />
        <select
          className={styles.sort}
          value={sort}
          onChange={(e) => setSort(e.target.value as Sort)}
          aria-label={trans("discovery.list.sort.label")}
        >
          <option value="match">{trans("discovery.list.sort.match")}</option>
          <option value="followers">{trans("discovery.list.sort.followers")}</option>
          <option value="price">{trans("discovery.list.sort.price")}</option>
        </select>
        {platforms.map((pl) => (
          <Button
            key={pl}
            type="button"
            size="sm"
            variant={platform === pl ? "default" : "outline"}
            onClick={() => setPlatform(platform === pl ? null : pl)}
          >
            {pl}
          </Button>
        ))}
        <Button
          type="button"
          size="sm"
          variant={verifiedOnly ? "default" : "outline"}
          onClick={() => setVerifiedOnly((v) => !v)}
        >
          {trans("discovery.list.verifiedOnly")}
        </Button>
        <Button
          type="button"
          size="sm"
          variant={hideFlagged ? "default" : "outline"}
          onClick={() => setHideFlagged((v) => !v)}
        >
          {trans("discovery.list.hideFlagged")}
        </Button>
        <label className={styles.fairness}>
          <span className={common.hint}>
            {trans("discovery.list.fairness")}
            {!hasRerank ? ` · ${trans("discovery.list.fairnessOff")}` : ""}
          </span>
          <Switch checked={fair && hasRerank} onCheckedChange={setFair} disabled={!hasRerank} />
        </label>
      </div>

      <div className={styles.columns}>
        <Card className={styles.tableCard}>
          <CardContent className={styles.tableBody}>
            {ranking.isLoading && !data ? (
              <div className={common.stack}>
                <Skeleton className={styles.skeletonRow} />
                <Skeleton className={styles.skeletonRow} />
                <Skeleton className={styles.skeletonRow} />
              </div>
            ) : notReady ? (
              <p className={styles.emptyNote}>{trans("discovery.list.publishFirst")}</p>
            ) : !data?.items.length ? (
              <p className={styles.emptyNote}>{trans("discovery.list.emptyBody")}</p>
            ) : (
              <>
                <div className={styles.head}>
                  <span />
                  <span>#</span>
                  <span>{trans("discovery.list.columns.creator")}</span>
                  <span>{trans("discovery.list.columns.bundle")}</span>
                  <span>{trans("discovery.list.columns.fit")}</span>
                  <span className={styles.right}>{trans("discovery.list.columns.match")}</span>
                </div>
                <ul className={styles.list}>
                  {rows.map((item) => (
                    <RankedRow
                      key={item.match_score_id}
                      campaignId={id}
                      item={item}
                      cap={cap}
                      selected={selected.has(item.creator.id)}
                      onToggle={() => toggle(item.creator.id)}
                    />
                  ))}
                </ul>
                <p className={styles.footer}>
                  {trans("discovery.list.showing", {
                    shown: rows.length,
                    total: data.items.length,
                    selected: selected.size,
                  })}
                </p>
              </>
            )}
          </CardContent>
        </Card>

        <aside className={common.stack}>
          {p ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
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
                      budget
                        ? trans("discovery.list.numbers.budgetValue", {
                            top: formatCurrency(top20),
                            budget: formatCurrency(budget),
                          })
                        : trans("discovery.list.numbers.noBudget")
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
              <CardTitle className={common.cardTitleWithIcon}>
                {trans("discovery.list.shortlistTitle")}
                <Badge variant={selected.size ? "default" : "secondary"}>
                  {trans("discovery.list.selectedCount", { count: selected.size })}
                </Badge>
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stack}>
              {chosen.length ? (
                <ul className={styles.shortlist}>
                  {chosen.map((i) => (
                    <li key={i.creator.id} className={styles.shortlistRow}>
                      <span className={styles.avatar}>{initials(i.creator.display_name)}</span>
                      <span className={common.textColumn}>
                        <span className={styles.name}>{i.creator.display_name}</span>
                        <span className={common.hint}>
                          {trans("discovery.list.rankMatch", {
                            rank: i.rank ?? 0,
                            match: percent(i.scores.reciprocal),
                          })}
                        </span>
                      </span>
                      <span className={common.numeric}>
                        {i.creator.quote !== null ? formatCurrency(i.creator.quote) : "—"}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={common.hint}>{trans("discovery.list.shortlistEmpty")}</p>
              )}
              {chosen.length ? (
                <p className={styles.total}>
                  <span>{trans("discovery.list.totalAtCard")}</span>
                  <span className={common.numeric}>{formatCurrency(chosenTotal)}</span>
                </p>
              ) : null}
              {chosen.length && budget ? (
                <p className={common.hint}>
                  {trans("discovery.list.shareOfBudget", {
                    share: Math.round((chosenTotal / budget) * 100),
                    budget: formatCurrency(budget),
                  })}
                </p>
              ) : null}
              <Button type="button" onClick={inviteSelected} disabled={selected.size === 0}>
                <Send data-icon="inline-start" />
                {trans("discovery.list.inviteSelected", { count: selected.size })}
              </Button>
            </CardContent>
          </Card>

          {p ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <Scale className={common.iconMuted} aria-hidden />
                  {trans("discovery.list.savedTitle")}
                  <Badge variant="secondary">
                    {trans("discovery.list.savedAll", { count: p.scored })}
                  </Badge>
                </CardTitle>
              </CardHeader>
              <CardContent className={common.stackSmall}>
                <p className={common.hint}>{trans("discovery.list.savedBody")}</p>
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
                  className={buttonVariants({ variant: "ghost", size: "sm" })}
                >
                  {trans("discovery.list.workflow")}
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
  cap,
  selected,
  onToggle,
}: {
  campaignId: string;
  item: RecommendationItem;
  cap: number | null;
  selected: boolean;
  onToggle: () => void;
}) {
  const c = item.creator;
  const engagement = evidenceNumber(item, "engagement_rate");
  const warnings = item.evidence.filter((e) => e.kind === "WARNING");
  const flagged = item.eligibility_status !== "PASS";
  const quote = c.quote;
  const gap = quote !== null && cap !== null ? cap - quote : null;
  return (
    <li className={mergeClassProp(styles.row, selected && styles.rowSelected)}>
      <span className={styles.check}>
        <Checkbox checked={selected} onCheckedChange={onToggle} aria-label={c.display_name} />
      </span>
      <span className={styles.rank}>{item.rank}</span>
      <div className={styles.creator}>
        <span className={styles.avatar}>{initials(c.display_name)}</span>
        <div className={common.textColumn}>
          <span className={styles.nameLine}>
            <Link to={paths.dashboard.creatorDetailFor(c.id, campaignId)} className={styles.name}>
              {c.display_name}
            </Link>
            {c.verified ? (
              <Badge className={common.badgeSuccess}>{trans("discovery.list.verified")}</Badge>
            ) : null}
            {flagged ? (
              <Badge className={common.badgeWarning}>
                {trans("discovery.list.flags", { count: warnings.length || 1 })}
              </Badge>
            ) : null}
          </span>
          <span className={common.hint}>
            {[c.city, c.languages.join(", ").toUpperCase(), c.platforms.join(", ")]
              .filter(Boolean)
              .join(" · ")}
          </span>
          <span className={styles.evidence}>
            {[
              c.headline,
              c.followers !== null
                ? trans("discovery.list.followersLine", { n: compactNumber(c.followers) })
                : null,
              engagement !== null
                ? trans("discovery.list.engagementLine", {
                    v: (engagement * 100).toFixed(1),
                    when: c.as_of ? new Date(c.as_of).toLocaleDateString() : "—",
                  })
                : null,
              c.categories.slice(0, 3).join(", "),
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
          {flagged ? (
            <span className={styles.flagNote}>
              <span>
                {warnings[0]?.value_text ?? trans("discovery.list.reviewNote")}{" "}
                {trans("discovery.list.flagsRatherThanExcludes")}
              </span>
              <Link
                to={paths.dashboard.campaignWhyCreator(campaignId, c.id)}
                className={common.link}
              >
                {trans("discovery.list.whyRanked", { rank: item.rank ?? 0 })} →
              </Link>
            </span>
          ) : (
            <Link
              to={paths.dashboard.campaignWhyCreator(campaignId, c.id)}
              className={styles.whyLink}
            >
              {trans("discovery.list.whyRanked", { rank: item.rank ?? 0 })} →
            </Link>
          )}
        </div>
      </div>
      <div className={styles.bundle}>
        <span className={styles.price}>{quote !== null ? formatCurrency(quote) : "—"}</span>
        <span className={common.hint}>
          {quote === null
            ? trans("discovery.list.noCardRate")
            : gap === null
              ? trans("discovery.list.cardRate")
              : gap >= 0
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
