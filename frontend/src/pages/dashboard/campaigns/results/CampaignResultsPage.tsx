import {
  CheckCircle2,
  Clock,
  Download,
  Eye,
  Handshake,
  IndianRupee,
  MousePointerClick,
  RefreshCw,
  Repeat,
  Scale,
  Star,
  Target,
  Users,
  Wallet,
} from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Spinner } from "@/components/ui/spinner";
import { statusLabel, storeImportedBrief } from "@/features/campaigns/campaignDisplay";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import type { CampaignStatus } from "@/services/Campaigns/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { CampaignResultRow } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { downloadCsv } from "@/utils/downloadCsv";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { plural } from "@/utils/plural";

import { Breadcrumb } from "../discovery/Breadcrumb";
import { compactNumber, initials, percent } from "../discovery/format";
import styles from "./CampaignResultsPage.module.scss";

function ratio(r: CampaignResultRow): number | null {
  return r.views_per_post && r.median_views ? r.views_per_post / r.median_views : null;
}

// E08 · Campaign results: what the campaign delivered for the money, creator by creator, and
// the honest check that matters for matching: did the highest-ranked creators do best?
export function CampaignResultsPage() {
  const { id = "" } = useParams();
  const { navigateTo } = useAppNavigate();
  const results = useApi((signal) => proposalService.campaignResults(signal, id), {
    immediate: true,
  });
  // "Run it again": the brief is carried into a new draft through the same door D06's
  // "Import brief" uses, so the brand lands on D07 with the text filled in.
  const again = useApi((signal) => campaignService.get(signal, id), {
    onSuccess: (campaign) => {
      storeImportedBrief(campaign.raw_brief ?? "");
      navigateTo(paths.dashboard.newCampaign.root);
    },
  });

  if (results.error)
    return <ErrorScreen error={results.error} onRetry={() => void results.execute()} />;
  if (!results.data) return <PageLoader />;
  const r = results.data;
  const measured = r.rows.filter((row) => ratio(row) !== null);
  const beat = measured.filter((row) => (ratio(row) ?? 0) >= 1).length;
  const best = [...measured].sort((a, b) => (ratio(b) ?? 0) - (ratio(a) ?? 0))[0];
  const maxRatio = Math.max(2, ...measured.map((row) => ratio(row) ?? 0));
  const unrated = r.rows.filter((row) => row.status === "COMPLETED" && row.my_rating === null);
  const usedShare = r.budget_max ? r.committed / r.budget_max : null;
  // What the creators' own medians predicted for the posts that were counted.
  const forecast = measured.reduce(
    (sum, row) => sum + (row.median_views ?? 0) * (row.posts ?? 0),
    0,
  );
  const closed = Boolean(r.ends_on && Date.parse(r.ends_on) < Date.now());
  // Posts are counted until a week after the campaign ends; until then the totals can move.
  const settleDay = r.ends_on
    ? new Date(Date.parse(`${r.ends_on}T00:00:00`) + 7 * 86_400_000)
    : null;
  const provisional = Boolean(settleDay && settleDay.getTime() > Date.now());

  const exportCsv = () =>
    downloadCsv(
      `results-${id}.csv`,
      [
        "creator",
        "rank",
        "match",
        "paid",
        "posts",
        "views",
        "expected_per_post",
        "actual_per_post",
        "cost_per_1k",
        "you_rated",
      ],
      r.rows.map((row) => [
        row.creator_name,
        row.rank,
        row.match,
        row.amount,
        row.posts,
        row.views,
        row.median_views,
        row.views_per_post,
        row.cost_per_1k !== null ? Math.round(row.cost_per_1k) : null,
        row.my_rating,
      ]),
    );

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("results.crumbCampaigns"), to: paths.dashboard.campaigns },
              { label: r.title, to: paths.dashboard.campaignDetail(r.campaign_id) },
              { label: trans("results.crumb") },
            ]}
          />
          <h1 className={styles.titleLine}>
            {closed && r.ends_on
              ? trans("results.titleClosed", {
                  date: new Date(r.ends_on).toLocaleDateString(undefined, {
                    day: "numeric",
                    month: "long",
                  }),
                })
              : trans("results.title")}
            <Badge variant="outline">{statusLabel(r.status as CampaignStatus)}</Badge>
            {provisional && r.rows.length ? (
              <Badge className={common.badgeWarning}>
                <Clock data-icon="inline-start" />
                {trans("results.provisional")}
              </Badge>
            ) : null}
          </h1>
          <p className={common.pageDescription}>
            {[
              r.title,
              plural(r.total, "results.creatorsOne", "results.creators"),
              r.budget_max
                ? trans("results.spentOf", {
                    spent: formatCurrency(r.committed),
                    budget: formatCurrency(r.budget_max),
                  })
                : formatCurrency(r.committed),
            ].join(" · ")}
          </p>
          {provisional && r.rows.length && settleDay ? (
            <p className={common.hint}>
              {trans("results.provisionalNote", {
                date: settleDay.toLocaleDateString(undefined, { day: "numeric", month: "short" }),
              })}
            </p>
          ) : null}
        </div>
        <div className={common.rowWrap}>
          <Button type="button" variant="outline" onClick={exportCsv} disabled={!r.rows.length}>
            <Download data-icon="inline-start" />
            {trans("results.export")}
          </Button>
          <Link
            to={paths.dashboard.collaborationsFor(r.campaign_id)}
            className={buttonVariants({ variant: "outline" })}
          >
            <Handshake data-icon="inline-start" />
            {trans("results.board")}
          </Link>
          <Button type="button" onClick={() => void again.execute()} disabled={again.isLoading}>
            {again.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Repeat data-icon="inline-start" />
            )}
            {trans("results.runAgain")}
          </Button>
        </div>
      </header>
      {again.error ? (
        <Alert variant="destructive">
          <AlertDescription>{trans("results.runAgainFailed")}</AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.stats}>
        <Stat
          icon={<Eye className={common.iconMuted} aria-hidden />}
          label={trans("results.reach")}
          value={r.views !== null ? compactNumber(r.views) : "—"}
          note={
            r.views !== null && forecast > 0
              ? trans("results.reachVsForecast", {
                  forecast: compactNumber(Math.round(forecast)),
                  x: (r.views / forecast).toFixed(1),
                })
              : trans("results.reachNote")
          }
          good={r.views !== null && forecast > 0 && r.views >= forecast}
        />
        <Stat
          icon={<MousePointerClick className={common.iconMuted} aria-hidden />}
          label={trans("results.clicks")}
          value="—"
          note={trans("results.clicksNote")}
        />
        <Stat
          icon={<IndianRupee className={common.iconMuted} aria-hidden />}
          label={trans("results.cost1k")}
          value={r.cost_per_1k !== null ? formatCurrency(Math.round(r.cost_per_1k)) : "—"}
          note={trans("results.cost1kNote")}
        />
        <Stat
          icon={<CheckCircle2 className={common.iconMuted} aria-hidden />}
          label={trans("results.delivered")}
          value={`${r.completed}/${r.total}`}
          note={trans("results.deliveredNote")}
        />
      </div>

      <div className={styles.columns}>
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Users className={common.iconMuted} aria-hidden />
                {trans("results.byCreator")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {r.rows.length ? (
                <div className={styles.table} role="table">
                  <div className={mergeClassProp(styles.tr, styles.thead)} role="row">
                    {(
                      [
                        "creator",
                        "rank",
                        "match",
                        "paid",
                        "expected",
                        "actual",
                        "cost",
                        "rated",
                      ] as const
                    ).map((k) => (
                      <span
                        key={k}
                        role="columnheader"
                        className={k === "creator" ? undefined : styles.right}
                      >
                        {trans(`results.columns.${k}`)}
                      </span>
                    ))}
                  </div>
                  {r.rows.map((row) => (
                    <Link
                      key={row.collaboration_id}
                      to={paths.dashboard.collaborationDetail(row.collaboration_id)}
                      className={styles.tr}
                      role="row"
                    >
                      <span role="cell" className={styles.who}>
                        <span className={styles.avatar} aria-hidden>
                          {initials(row.creator_name)}
                        </span>
                        {row.creator_name}
                      </span>
                      <span role="cell" className={mergeClassProp(styles.right, common.numeric)}>
                        {row.rank ?? "—"}
                      </span>
                      <span role="cell" className={styles.right}>
                        {row.match !== null ? (
                          <Badge className={styles.matchBadge}>{percent(row.match)}</Badge>
                        ) : (
                          "—"
                        )}
                      </span>
                      <span role="cell" className={mergeClassProp(styles.right, common.numeric)}>
                        {row.amount !== null ? formatCurrency(row.amount) : "—"}
                      </span>
                      <span
                        role="cell"
                        className={mergeClassProp(styles.right, common.numeric, common.hint)}
                      >
                        {row.median_views !== null
                          ? compactNumber(Math.round(row.median_views))
                          : "—"}
                      </span>
                      <span
                        role="cell"
                        className={mergeClassProp(styles.right, common.numeric, styles.strong)}
                      >
                        {row.views_per_post !== null
                          ? compactNumber(Math.round(row.views_per_post))
                          : "—"}
                      </span>
                      <span role="cell" className={mergeClassProp(styles.right, common.numeric)}>
                        {row.cost_per_1k !== null
                          ? formatCurrency(Math.round(row.cost_per_1k))
                          : "—"}
                      </span>
                      <span role="cell" className={styles.right}>
                        {row.my_rating ? (
                          <span
                            className={styles.stars}
                            aria-label={trans("results.ratedLabel", { n: row.my_rating })}
                          >
                            {Array.from({ length: 5 }, (_, i) => (
                              <Star
                                key={i}
                                className={mergeClassProp(
                                  styles.star,
                                  i < (row.my_rating ?? 0) && styles.starOn,
                                )}
                                aria-hidden
                              />
                            ))}
                          </span>
                        ) : (
                          <Badge variant="outline">
                            {row.status === "COMPLETED"
                              ? trans("results.notRated")
                              : trans(`collaborations.columns.${row.status}` as never)}
                          </Badge>
                        )}
                      </span>
                    </Link>
                  ))}
                </div>
              ) : (
                <p className={common.hint}>{trans("results.empty")}</p>
              )}
              {best && best.rank !== null ? (
                <p className={styles.callout}>
                  <Scale className={common.iconSmall} aria-hidden />
                  <span>
                    {trans("results.bestNote", {
                      name: best.creator_name,
                      x: (ratio(best) ?? 0).toFixed(1),
                      rank: best.rank,
                    })}
                  </span>
                </p>
              ) : null}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader className={styles.cardHeadRow}>
              <div className={common.stackSmall}>
                <CardTitle className={common.cardTitleWithIcon}>
                  <Target className={common.iconMuted} aria-hidden />
                  {trans("results.predictTitle")}
                </CardTitle>
                <CardDescription>
                  {measured.length
                    ? trans("results.predictSummary", { beat, n: measured.length })
                    : trans("results.predictNone")}
                </CardDescription>
              </div>
              <Badge variant="outline">{plural(measured.length, "results.creatorsOne", "results.creators")}</Badge>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <p className={common.mutedText}>{trans("results.predictBody")}</p>
              {measured.map((row) => {
                const x = ratio(row) ?? 0;
                return (
                  <div key={row.collaboration_id} className={styles.ratioRow}>
                    <span className={common.hint}>
                      {trans("results.rankShort", { rank: row.rank ?? "—" })}
                    </span>
                    <span>{row.creator_name}</span>
                    <span className={styles.ratioTrack} aria-hidden>
                      <span
                        className={mergeClassProp(styles.ratioFill, x < 1 && styles.ratioBelow)}
                        style={{ width: `${Math.min(100, (x / maxRatio) * 100)}%` }}
                      />
                      <span
                        className={styles.ratioTick}
                        style={{ left: `${(1 / maxRatio) * 100}%` }}
                      />
                    </span>
                    <span className={mergeClassProp(common.numeric, styles.right)}>
                      {x.toFixed(1)}×
                    </span>
                  </div>
                );
              })}
              <p className={common.hint}>{trans("results.predictLegend")}</p>
            </CardContent>
          </Card>
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Wallet className={common.iconMuted} aria-hidden />
                {trans("results.spendTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {usedShare !== null ? (
                <>
                  <div className={common.rowBetween}>
                    <span className={styles.bigNumber}>{percent(usedShare)}</span>
                    <span className={common.hint}>{trans("results.ofBudget")}</span>
                  </div>
                  <Progress value={Math.min(100, usedShare * 100)} />
                </>
              ) : null}
              <dl className={styles.facts}>
                <div className={common.rowBetween}>
                  <dt className={common.mutedText}>{trans("results.spent")}</dt>
                  <dd className={common.numeric}>{formatCurrency(r.committed)}</dd>
                </div>
                {r.budget_max ? (
                  <div className={common.rowBetween}>
                    <dt className={common.mutedText}>{trans("results.unspent")}</dt>
                    <dd className={common.numeric}>
                      {formatCurrency(Math.max(0, r.budget_max - r.committed))}
                    </dd>
                  </div>
                ) : null}
                <div className={common.rowBetween}>
                  <dt className={common.mutedText}>{trans("results.paid")}</dt>
                  <dd className={common.numeric}>{formatCurrency(r.paid_total)}</dd>
                </div>
                <div className={common.rowBetween}>
                  <dt className={common.mutedText}>{trans("results.toPay")}</dt>
                  <dd className={common.numeric}>
                    {formatCurrency(Math.max(0, r.committed - r.paid_total))}
                  </dd>
                </div>
              </dl>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <RefreshCw className={common.iconMuted} aria-hidden />
                {trans("results.nextTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.next}>
              {(["results", "matching", "profile"] as const).map((k) => (
                <div key={k} className={styles.nextRow}>
                  <span className={styles.nextLabel}>{trans(`results.next.${k}.label`)}</span>
                  <span className={common.mutedText}>{trans(`results.next.${k}.body`)}</span>
                </div>
              ))}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Star className={common.iconMuted} aria-hidden />
                {trans("results.rateTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {unrated.length ? (
                unrated.map((row) => (
                  <Link
                    key={row.collaboration_id}
                    to={paths.dashboard.collaborationDetail(row.collaboration_id)}
                    className={styles.who}
                  >
                    <span className={styles.avatar} aria-hidden>
                      {initials(row.creator_name)}
                    </span>
                    <span className={common.textColumn}>
                      <strong>{row.creator_name}</strong>
                      <span className={common.hint}>
                        {[
                          trans("results.ratingPending"),
                          row.views !== null && row.amount !== null
                            ? trans("results.viewsFor", {
                                views: compactNumber(row.views),
                                amount: formatCurrency(row.amount),
                              })
                            : null,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </span>
                  </Link>
                ))
              ) : (
                <p className={common.hint}>
                  {trans(r.completed ? "results.allRated" : "results.nothingToRate")}
                </p>
              )}
              <p className={common.hint}>{trans("results.rateNote")}</p>
              {unrated.length ? (
                <Link
                  to={paths.dashboard.collaborationDetail(unrated[0].collaboration_id)}
                  className={buttonVariants()}
                >
                  <Star data-icon="inline-start" />
                  {trans("results.rateTitle")}
                </Link>
              ) : null}
            </CardContent>
          </Card>
        </aside>
      </div>
    </section>
  );
}

function Stat({
  icon,
  label,
  value,
  note,
  good,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  note: string;
  good?: boolean;
}) {
  return (
    <div className={styles.stat}>
      <span className={mergeClassProp(common.row, common.hint)}>
        {icon}
        {label}
      </span>
      <span className={styles.statValue}>{value}</span>
      <span className={mergeClassProp(common.hint, good && styles.good)}>{note}</span>
    </div>
  );
}

export { CampaignResultsPage as Component };
