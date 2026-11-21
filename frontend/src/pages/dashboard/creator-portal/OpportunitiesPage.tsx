import { Filter, ListOrdered, Lock, RefreshCw, SearchX } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { bundleTotal } from "@/features/creators/cardTotal";
import { useFeedMarks } from "@/features/creators/feedMarks";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import { CreatorProfileStatus } from "@/services/Creators/types";
import { proposalService } from "@/services/Proposals/proposalService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { OpportunityItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { OpportunityRow } from "./OpportunityRow";
import styles from "./OpportunitiesPage.module.scss";

const TOP_K = 50;
const PAGE = 10;
const DAY_MS = 86_400_000;
type Tab = "all" | "invited" | "saved" | "hidden";
type Sort = "best" | "pay" | "soonest";
type Timing = "any" | "now" | "soon" | "later";
const WINDOWS: Timing[] = ["any", "now", "soon", "later"];
const ANY = "any";
const LEFT_OUT_ANCHOR = "left-out";

/** The left-out rules the page has wording for (anything else shows its code). */
const RULE_KEYS = [
  "BUDGET",
  "CREATOR_BLOCK",
  "PLATFORM",
  "CONTENT_TYPE",
  "LANGUAGE",
  "GEOGRAPHY",
  "FOLLOWERS",
  "AVAILABILITY",
  "COMPETITOR",
] as const;
type RuleKey = (typeof RULE_KEYS)[number];
const isRule = (code: string): code is RuleKey => (RULE_KEYS as readonly string[]).includes(code);

/** Where a campaign's dates sit against today: running, starting within 30 days, or later. */
function windowOf(item: OpportunityItem, now: number): Timing {
  const start = item.campaign.starts_on ? Date.parse(item.campaign.starts_on) : null;
  const end = item.campaign.ends_on ? Date.parse(item.campaign.ends_on) : null;
  if (start === null) return "any";
  if (start <= now) return end === null || end + DAY_MS > now ? "now" : "any";
  return start - now <= 30 * DAY_MS ? "soon" : "later";
}

// B11 · Opportunities: the campaigns I'm eligible for, best for me first, each with the match
// from both sides, my card against their cap and a plain reason; and a count of everything that
// didn't reach me and why (my own limits, before any matching).
export function OpportunitiesPage() {
  const [tab, setTab] = useState<Tab>("all");
  const [sort, setSort] = useState<Sort>("best");
  const [platform, setPlatform] = useState<string>(ANY);
  const [timing, setTiming] = useState<Timing>("any");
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
  const { marks, toggleSaved, unhide } = useFeedMarks(profile.data?.id);

  // Arriving on "#left-out" (the "Why" link on a brand page, or a campaign that isn't in my
  // feed): the router doesn't scroll to an anchor, so bring the card into view once it exists.
  const { hash } = useLocation();
  const leftOutReady = Boolean(leftOut.data);
  useEffect(() => {
    if (hash === `#${LEFT_OUT_ANCHOR}` && leftOutReady)
      document.getElementById(LEFT_OUT_ANCHOR)?.scrollIntoView({ block: "start" });
  }, [hash, leftOutReady]);

  // Campaigns a brand invited me to and that still wait for my answer.
  const invited = useMemo(
    () =>
      new Set(
        (proposals.data?.items ?? [])
          .filter(
            (p) => p.my_side === "CREATOR" && p.initiated_by === "BRAND" && p.waiting_on === "ME",
          )
          .map((p) => p.campaign.id),
      ),
    [proposals.data],
  );
  const rates = profile.data?.rate_card ?? [];
  const all = useMemo(() => feed.data?.items ?? [], [feed.data]);
  const visible = useMemo(() => all.filter((i) => !(i.campaign.id in marks.hidden)), [all, marks]);
  const counts = {
    all: visible.length,
    invited: visible.filter((i) => invited.has(i.campaign.id)).length,
    saved: visible.filter((i) => marks.saved.includes(i.campaign.id)).length,
    hidden: all.length - visible.length,
  };
  const activeTab: Tab = tab === "hidden" && !counts.hidden ? "all" : tab;
  const items = useMemo(() => {
    const now = Date.now();
    const pool =
      activeTab === "hidden" ? all.filter((i) => i.campaign.id in marks.hidden) : visible;
    const filtered = pool.filter(
      (i) =>
        (activeTab !== "invited" || invited.has(i.campaign.id)) &&
        (activeTab !== "saved" || marks.saved.includes(i.campaign.id)) &&
        (platform === ANY || i.campaign.platforms.includes(platform)) &&
        (timing === "any" || windowOf(i, now) === timing),
    );
    const sorted = [...filtered];
    if (sort === "pay")
      sorted.sort((a, b) => (b.campaign.max_rate_inr ?? 0) - (a.campaign.max_rate_inr ?? 0));
    if (sort === "soonest")
      sorted.sort(
        (a, b) =>
          Date.parse(a.campaign.starts_on ?? "9999") - Date.parse(b.campaign.starts_on ?? "9999"),
      );
    return sorted;
  }, [all, visible, activeTab, invited, marks, platform, timing, sort]);
  const platforms = useMemo(
    () => [...new Set(all.flatMap((i) => i.campaign.platforms))].sort(),
    [all],
  );

  // No profile (404), or a profile that isn't published or has no vector yet (409): the feed is
  // locked until setup is finished, which is a state of the screen, not an error.
  const status = feed.errorResponse?.status;
  const unpublished =
    profile.response !== undefined &&
    (profile.data === null || profile.data?.status !== CreatorProfileStatus.Published);
  const locked = status === 404 || status === 409 || (unpublished && !feed.data);
  if (feed.error && !locked)
    return <ErrorScreen error={feed.error} onRetry={() => void feed.execute()} />;

  const loading = feed.isLoading && !feed.data && !locked;
  const lo = leftOut.data;
  const notReached = lo ? lo.published - lo.eligible : 0;
  const total = all.length;
  const topRules = lo
    ? Object.entries(lo.by_rule)
        .filter(([code, n]) => n > 0 && isRule(code))
        .sort(([, a], [, b]) => b - a)
        .slice(0, 2)
        .map(([code]) => trans(`opportunities.feed.rulesShort.${code as RuleKey}`))
    : [];
  const floorIsWhy = Boolean(lo?.by_rule.BUDGET);
  const filtersOn = platform !== ANY || timing !== "any";

  if (locked)
    return (
      <section className={styles.root}>
        <header className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("opportunities.title")}</h1>
          <p className={common.pageDescription}>{trans("opportunities.description")}</p>
        </header>
        <Card className={common.cardRoomy}>
          <CardContent>
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Lock />
                </EmptyMedia>
                <EmptyTitle>{trans("opportunities.lockedTitle")}</EmptyTitle>
                <EmptyDescription>{trans("opportunities.publishFirst")}</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Link to={paths.dashboard.creatorSetup.root} className={buttonVariants()}>
                  {trans("opportunities.finishSetup")}
                </Link>
              </EmptyContent>
            </Empty>
          </CardContent>
        </Card>
      </section>
    );

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("opportunities.title")}</h1>
          <p className={common.pageDescription}>
            {lo
              ? [
                  trans("opportunities.feed.summary", { shown: total, open: lo.published }),
                  notReached
                    ? topRules.length
                      ? trans("opportunities.feed.summaryLeftMostly", {
                          left: notReached,
                          rules: topRules.join(trans("opportunities.feed.and")),
                        })
                      : trans("opportunities.feed.summaryLeft", { left: notReached })
                    : null,
                ]
                  .filter(Boolean)
                  .join(" ")
              : trans("opportunities.description")}{" "}
            {notReached ? (
              <a href={`#${LEFT_OUT_ANCHOR}`} className={common.link}>
                {trans("opportunities.feed.seeWhy")}
              </a>
            ) : null}
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          onClick={() => void refresh.execute()}
          disabled={refresh.isLoading || loading}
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
          <Tabs
            value={activeTab}
            onValueChange={(value) => {
              setTab(value as Tab);
              setShown(PAGE);
            }}
          >
            <TabsList>
              {(["all", "invited", "saved", "hidden"] as const)
                .filter((t) => t !== "hidden" || counts.hidden > 0)
                .map((t) => (
                  <TabsTrigger key={t} value={t}>
                    {trans(`opportunities.feed.tabs.${t}`)}
                    <span className={styles.tabCount}>{counts[t]}</span>
                  </TabsTrigger>
                ))}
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
                  {trans(`creatorView.platformName.${p}` as TranslationKey) || p}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={timing} onValueChange={(value) => setTiming(value as Timing)}>
            <SelectTrigger
              className={styles.select}
              aria-label={trans("opportunities.feed.window")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {WINDOWS.map((w) => (
                <SelectItem key={w} value={w}>
                  {trans(`opportunities.feed.windows.${w}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </span>
        <label className={styles.sort}>
          <span className={common.mutedText}>{trans("opportunities.feed.sort")}</span>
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
        </label>
      </div>

      <div className={styles.columns}>
        <div className={common.stack}>
          {loading ? (
            <div className={common.stack} aria-busy aria-label={trans("opportunities.computing")}>
              {[0, 1, 2].map((n) => (
                <div key={n} className={styles.skeletonCard}>
                  <Skeleton className={styles.skeletonAvatar} />
                  <div className={common.stackSmall}>
                    <Skeleton className={styles.skeletonTitle} />
                    <Skeleton className={styles.skeletonLine} />
                    <Skeleton className={styles.skeletonLine} />
                  </div>
                </div>
              ))}
            </div>
          ) : items.length ? (
            <>
              {items.slice(0, shown).map((item) => (
                <OpportunityRow
                  key={item.match_score_id}
                  item={item}
                  cardTotal={bundleTotal(rates, item.campaign.content_types)}
                  invited={invited.has(item.campaign.id)}
                  saved={marks.saved.includes(item.campaign.id)}
                  onToggleSaved={() => toggleSaved(item.campaign.id)}
                  hiddenReason={marks.hidden[item.campaign.id]}
                  onRestore={() => unhide(item.campaign.id)}
                />
              ))}
              {items.length > shown ? (
                <Button
                  type="button"
                  variant="outline"
                  className={styles.more}
                  onClick={() => setShown(shown + PAGE)}
                >
                  {trans("opportunities.feed.showMore", { n: items.length - shown })}
                </Button>
              ) : null}
            </>
          ) : (
            <Card className={common.cardRoomy}>
              <CardContent>
                <Empty>
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <SearchX />
                    </EmptyMedia>
                    <EmptyTitle>
                      {trans(
                        total === 0
                          ? "opportunities.emptyTitle"
                          : `opportunities.feed.emptyTab.${filtersOn ? "filtered" : activeTab}`,
                      )}
                    </EmptyTitle>
                    <EmptyDescription>
                      {total === 0
                        ? trans(notReached ? "opportunities.emptyLeftOut" : "opportunities.empty")
                        : trans("opportunities.feed.emptyTabBody")}
                    </EmptyDescription>
                  </EmptyHeader>
                  {total > 0 && (filtersOn || activeTab !== "all") ? (
                    <EmptyContent>
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => {
                          setTab("all");
                          setPlatform(ANY);
                          setTiming("any");
                        }}
                      >
                        {trans("opportunities.feed.showAll")}
                      </Button>
                    </EmptyContent>
                  ) : null}
                </Empty>
              </CardContent>
            </Card>
          )}
        </div>

        <aside className={common.stack}>
          {lo ? (
            <Card className={mergeClassProp(common.cardRoomy, styles.leftOut)} id={LEFT_OUT_ANCHOR}>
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
                        <dt>{isRule(code) ? trans(`opportunities.feed.rules.${code}`) : code}</dt>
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
                  to={
                    floorIsWhy ? paths.dashboard.myProfileTab("rates") : paths.dashboard.myProfile
                  }
                  className={mergeClassProp(
                    buttonVariants({ variant: "outline", size: "sm" }),
                    styles.review,
                  )}
                >
                  {trans(
                    floorIsWhy
                      ? "opportunities.feed.reviewFloor"
                      : "opportunities.feed.reviewLimits",
                  )}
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
