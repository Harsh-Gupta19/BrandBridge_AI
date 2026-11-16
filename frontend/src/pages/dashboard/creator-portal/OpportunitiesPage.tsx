import { Filter, ListOrdered, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { bundleTotal } from "@/features/creators/cardTotal";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import { proposalService } from "@/services/Proposals/proposalService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { OpportunityRow } from "./OpportunityRow";
import styles from "./OpportunitiesPage.module.scss";

const TOP_K = 50;
const PAGE = 10;
type Tab = "all" | "invited";
type Sort = "best" | "pay" | "soonest";
const ANY = "any";

// B11 · Opportunities: the campaigns I'm eligible for, best for me first, each with the match
// from both sides, my card against their cap and a plain reason; and a count of everything that
// didn't reach me and why (my own limits, before any matching).
export function OpportunitiesPage() {
  const [tab, setTab] = useState<Tab>("all");
  const [sort, setSort] = useState<Sort>("best");
  const [platform, setPlatform] = useState<string>(ANY);
  const [shown, setShown] = useState(PAGE);
  const feed = useApi((signal) => recommendationService.opportunities(signal, TOP_K), {
    immediate: true,
  });
  const refresh = useApi((signal) => recommendationService.refreshOpportunities(signal, TOP_K), {
    onSuccess: () => {
      void feed.execute();
      void leftOut.execute();
    },
  });
  const leftOut = useApi((signal) => recommendationService.leftOut(signal), { immediate: true });
  const profile = useApi(creatorService.getMine, { immediate: true });
  const proposals = useApi((signal) => proposalService.list(signal, "incoming"), {
    immediate: true,
  });
  const notReady = feed.errorResponse?.status === 409;

  const invited = useMemo(
    () =>
      new Set(
        (proposals.data?.items ?? [])
          .filter((p) => p.my_side === "CREATOR" && p.waiting_on === "ME")
          .map((p) => p.campaign.id),
      ),
    [proposals.data],
  );
  const rates = profile.data?.rate_card ?? [];
  const items = useMemo(() => {
    const all = (feed.data?.items ?? []).filter(
      (i) =>
        (tab === "all" || invited.has(i.campaign.id)) &&
        (platform === ANY || i.campaign.platforms.includes(platform)),
    );
    const sorted = [...all];
    if (sort === "pay")
      sorted.sort((a, b) => (b.campaign.max_rate_inr ?? 0) - (a.campaign.max_rate_inr ?? 0));
    if (sort === "soonest")
      sorted.sort(
        (a, b) =>
          Date.parse(a.campaign.starts_on ?? "9999") - Date.parse(b.campaign.starts_on ?? "9999"),
      );
    return sorted;
  }, [feed.data, tab, invited, platform, sort]);
  const platforms = useMemo(
    () => [...new Set((feed.data?.items ?? []).flatMap((i) => i.campaign.platforms))].sort(),
    [feed.data],
  );

  if (feed.error && !notReady)
    return <ErrorScreen error={feed.error} onRetry={() => void feed.execute()} />;
  if (feed.isLoading && !feed.data) return <PageLoader />;
  const lo = leftOut.data;
  const notReached = lo ? lo.published - lo.eligible : 0;
  const total = feed.data?.items.length ?? 0;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("opportunities.title")}</h1>
          <p className={common.pageDescription}>
            {lo
              ? trans("opportunities.feed.summary", {
                  shown: total,
                  open: lo.published,
                  left: notReached,
                })
              : trans("opportunities.description")}{" "}
            {notReached ? (
              <a href="#left-out" className={common.link}>
                {trans("opportunities.feed.seeWhy")}
              </a>
            ) : null}
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          onClick={() => void refresh.execute()}
          disabled={refresh.isLoading}
        >
          {refresh.isLoading ? (
            <Spinner data-icon="inline-start" />
          ) : (
            <RefreshCw data-icon="inline-start" />
          )}
          {trans("opportunities.refresh")}
        </Button>
      </header>

      <div className={styles.toolbar}>
        <span className={common.rowWrap}>
          <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
            <TabsList>
              <TabsTrigger value="all">
                {trans("opportunities.feed.tabs.all")}
                <span className={styles.tabCount}>{total}</span>
              </TabsTrigger>
              <TabsTrigger value="invited">
                {trans("opportunities.feed.tabs.invited")}
                <span className={styles.tabCount}>
                  {(feed.data?.items ?? []).filter((i) => invited.has(i.campaign.id)).length}
                </span>
              </TabsTrigger>
            </TabsList>
          </Tabs>
          <Select value={platform} onValueChange={setPlatform}>
            <SelectTrigger
              className={styles.select}
              aria-label={trans("opportunities.feed.platform")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ANY}>{trans("opportunities.feed.platformAny")}</SelectItem>
              {platforms.map((p) => (
                <SelectItem key={p} value={p}>
                  {trans(`creatorView.platformName.${p}` as never) || p}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </span>
        <Select value={sort} onValueChange={(value) => setSort(value as Sort)}>
          <SelectTrigger className={styles.select} aria-label={trans("opportunities.feed.sort")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(["best", "pay", "soonest"] as const).map((s) => (
              <SelectItem key={s} value={s}>
                {trans(`opportunities.feed.sorts.${s}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className={styles.columns}>
        <div className={common.stack}>
          {notReady ? (
            <Card className={common.cardRoomy}>
              <CardContent className={styles.empty}>
                <p className={common.mutedText}>{trans("opportunities.publishFirst")}</p>
              </CardContent>
            </Card>
          ) : items.length ? (
            <>
              {items.slice(0, shown).map((item) => (
                <OpportunityRow
                  key={item.match_score_id}
                  item={item}
                  cardTotal={bundleTotal(rates, item.campaign.content_types)}
                  invited={invited.has(item.campaign.id)}
                />
              ))}
              {items.length > shown ? (
                <Button
                  type="button"
                  variant="outline"
                  className={styles.more}
                  onClick={() => setShown(shown + PAGE)}
                >
                  {trans("opportunities.feed.showMore", {
                    n: Math.min(PAGE, items.length - shown),
                  })}
                </Button>
              ) : null}
            </>
          ) : (
            <Card className={common.cardRoomy}>
              <CardContent className={styles.empty}>
                <p className={common.mutedText}>{trans("opportunities.empty")}</p>
              </CardContent>
            </Card>
          )}
        </div>

        <aside className={common.stack}>
          {lo ? (
            <Card className={common.cardRoomy} id="left-out">
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <Filter className={common.iconMuted} aria-hidden />
                  {trans("opportunities.feed.leftTitle", { n: notReached })}
                </CardTitle>
                <CardDescription>{trans("opportunities.feed.leftBody")}</CardDescription>
              </CardHeader>
              <CardContent className={common.stackSmall}>
                {lo.paused ? (
                  <p className={common.mutedText}>{trans("opportunities.feed.paused")}</p>
                ) : (
                  <dl className={styles.rules}>
                    {Object.entries(lo.by_rule).map(([code, n]) => (
                      <div key={code} className={common.rowBetween}>
                        <dt>{trans(`opportunities.feed.rules.${code}` as never) || code}</dt>
                        <dd className={common.numeric}>{n}</dd>
                      </div>
                    ))}
                    {lo.unreadable ? (
                      <div className={common.rowBetween}>
                        <dt className={common.hint}>{trans("opportunities.feed.unreadable")}</dt>
                        <dd className={common.numeric}>{lo.unreadable}</dd>
                      </div>
                    ) : null}
                    <div className={mergeClassProp(common.rowBetween, styles.totalRow)}>
                      <dt>{trans("opportunities.feed.total")}</dt>
                      <dd className={common.numeric}>{notReached}</dd>
                    </div>
                  </dl>
                )}
                {lo.eligible > total ? (
                  <p className={common.hint}>
                    {trans("opportunities.feed.gated", { n: lo.eligible - total })}
                  </p>
                ) : null}
                <Link
                  to={paths.dashboard.myProfile}
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  {trans("opportunities.feed.reviewLimits")}
                </Link>
              </CardContent>
            </Card>
          ) : null}

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ListOrdered className={common.iconMuted} aria-hidden />
                {trans("opportunities.feed.howTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <ol className={styles.steps}>
                {(["limits", "compare", "sides", "sort"] as const).map((k, i) => (
                  <li key={k} className={styles.step}>
                    <span className={styles.stepNumber}>{i + 1}</span>
                    <span className={common.textColumn}>
                      <strong>{trans(`opportunities.feed.how.${k}.title`)}</strong>
                      <span className={common.hint}>
                        {trans(`opportunities.feed.how.${k}.body`)}
                      </span>
                    </span>
                  </li>
                ))}
              </ol>
              {feed.data?.generated_at ? (
                <p className={mergeClassProp(common.hint, styles.computed)}>
                  {trans("opportunities.computedAt", {
                    when: new Date(feed.data.generated_at).toLocaleString(),
                  })}
                </p>
              ) : null}
            </CardContent>
          </Card>
        </aside>
      </div>
    </section>
  );
}

export { OpportunitiesPage as Component };
