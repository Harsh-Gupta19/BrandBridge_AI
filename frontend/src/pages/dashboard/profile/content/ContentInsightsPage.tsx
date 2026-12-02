import { ExternalLink, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, Navigate } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertAction, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import { Platform } from "@/services/Creators/types";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { InsightPost, InsightsFilter } from "@/types/contentInsights";
import { taxonomyNames, type TaxonomyKind } from "@/types/taxonomy";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { FixTopicDialog } from "./FixTopicDialog";

import styles from "./ContentInsightsPage.module.scss";

const PAGE = 20;
const FILTERS: InsightsFilter[] = ["all", "cant_tell", "paid", "fixed"];
const contentAnalysisOn = () => import.meta.env.VITE_CONTENT_ANALYSIS_ENABLED === "true";

const readable = (id: string) => id.replace(/__/g, " › ").replace(/_/g, " ");
const percent = (share: number) => `${Math.round(share * 100)}%`;
const PAID_INTENTS = ["brand_sponsored", "affiliate_marketplace", "self_promotion"] as const;
/** "12% sponsored · 7% self-promotion" (v9 B17), in a fixed order; empty without paid posts. */
const paidSplit = (shares: Record<string, number>) =>
  PAID_INTENTS.filter((intent) => (shares[intent] ?? 0) > 0)
    .map((intent) =>
      trans(`contentInsights.stats.paidSplit.${intent}`, { percent: percent(shares[intent]) }),
    )
    .join(" · ");
const asPlatform = (value: string | null) =>
  value && (Object.values(Platform) as string[]).includes(value) ? (value as Platform) : null;

// B17 · Content insights: how BrandBridge reads each post, with a way to fix a post's topic.
export function ContentInsightsPage() {
  const overview = useApi((signal) => creatorService.getInsights(signal), {
    immediate: contentAnalysisOn(),
  });
  const taxonomy = useApi((signal) => taxonomyService.get(signal), {
    immediate: contentAnalysisOn(),
  });
  const names = useMemo(() => taxonomyNames(taxonomy.data), [taxonomy.data]);
  const name = (kind: TaxonomyKind, id: string | null) =>
    id ? (names[kind]?.[id] ?? readable(id)) : "";
  const [filter, setFilter] = useState<InsightsFilter>("all");
  const [offset, setOffset] = useState(0);
  const posts = useApi((signal, f: InsightsFilter, o: number) =>
    creatorService.getInsightPosts(signal, f, o, PAGE),
  );
  const loadPosts = posts.execute;
  useEffect(() => {
    if (contentAnalysisOn()) void loadPosts(filter, offset);
  }, [filter, offset, loadPosts]);
  const sync = useApi(
    (signal, creatorId: string) => creatorService.requestAnalysis(signal, creatorId),
    {
      onSuccess: () => void overview.execute(),
    },
  );
  const [fixing, setFixing] = useState<InsightPost | null>(null);

  // Content analysis off: there is no page (v9 B17 "flag off → page hidden").
  if (!contentAnalysisOn()) return <Navigate to={paths.dashboard.profile} replace />;
  if (overview.error)
    return <ErrorScreen error={overview.error} onRetry={() => void overview.execute()} />;
  if (!overview.data) return <PageLoader />;

  const data = overview.data;
  const preview = data.models.some((model) => model.status === "candidate");
  const page = posts.data;
  const refresh = () => {
    void overview.execute();
    void loadPosts(filter, offset);
  };

  return (
    <div className={styles.root}>
      <nav aria-label={trans("contentInsights.breadcrumbLabel")} className={styles.breadcrumb}>
        <Link to={paths.dashboard.profile} className={common.link}>
          {trans("contentInsights.crumbProfile")}
        </Link>
        <span aria-hidden>›</span>
        <span aria-current="page">{trans("contentInsights.title")}</span>
      </nav>

      <header className={styles.header}>
        <div className={styles.titleBlock}>
          <h1 className={common.pageTitle}>{trans("contentInsights.title")}</h1>
          <p className={common.mutedText}>{trans("contentInsights.subtitle")}</p>
        </div>
        <div className={styles.badges}>
          {preview && (
            <Badge className={common.badgeWarning}>
              {trans("creatorModelSummary.previewBadge")}
            </Badge>
          )}
          {!data.usable_for_matching && (
            <Badge variant="secondary">{trans("creatorModelSummary.notForMatching")}</Badge>
          )}
        </div>
      </header>

      {(data.status === "stale" || data.status === "pending") && (
        <Alert className={styles.stale}>
          <RefreshCw aria-hidden />
          <AlertDescription>
            {data.status === "pending"
              ? trans("contentInsights.pending")
              : data.stale_reasons.map((reason) => (
                  <p key={reason}>{trans(`creatorModelSummary.stale.${reason}`)}</p>
                ))}
          </AlertDescription>
          <AlertAction>
            <Button
              size="sm"
              variant="outline"
              disabled={sync.isLoading}
              onClick={() => void sync.execute(data.creator_id)}
            >
              {trans("contentInsights.syncNow")}
            </Button>
          </AlertAction>
        </Alert>
      )}

      <section className={styles.stats}>
        <Card className={styles.stat}>
          <CardContent className={styles.statBody}>
            <p className={styles.statLabel}>{trans("contentInsights.stats.read")}</p>
            <p className={styles.statValue}>
              {trans("contentInsights.stats.readValue", {
                read: data.posts_read,
                total: data.posts_total,
              })}
            </p>
            <p className={styles.statHint}>
              {trans("contentInsights.stats.gated", { count: data.posts_gated })}
            </p>
          </CardContent>
        </Card>
        <Card className={styles.stat}>
          <CardContent className={styles.statBody}>
            <p className={styles.statLabel}>{trans("contentInsights.stats.areas")}</p>
            <p className={styles.statValue}>{data.areas_count}</p>
            <p className={styles.statHint}>{trans("contentInsights.stats.areasHint")}</p>
          </CardContent>
        </Card>
        <Card className={styles.stat}>
          <CardContent className={styles.statBody}>
            <p className={styles.statLabel}>{trans("contentInsights.stats.paid")}</p>
            <p className={styles.statValue}>
              {data.paid_share == null
                ? trans("contentInsights.stats.paidNone")
                : percent(data.paid_share)}
            </p>
            <p className={styles.statHint}>
              {paidSplit(data.paid_shares) || trans("contentInsights.stats.paidHint")}
            </p>
          </CardContent>
        </Card>
        <Card className={styles.stat}>
          <CardContent className={styles.statBody}>
            <p className={styles.statLabel}>{trans("contentInsights.stats.fixes")}</p>
            <p className={styles.statValue}>{data.fixes}</p>
            <p className={styles.statHint}>{trans("contentInsights.stats.fixesHint")}</p>
          </CardContent>
        </Card>
      </section>

      <section className={styles.areasBlock}>
        <h2 className={styles.sectionTitle}>{trans("contentInsights.areasTitle")}</h2>
        {data.areas.length ? (
          <div className={styles.areas}>
            {data.areas.map((area) => (
              <Card key={area.category} className={styles.area}>
                <CardContent className={styles.areaBody}>
                  <div className={styles.areaHead}>
                    <span className={styles.areaName}>{name("category", area.category)}</span>
                    <span className={styles.areaShare}>{percent(area.share)}</span>
                  </div>
                  <Progress
                    value={Math.round(area.share * 100)}
                    aria-hidden
                    className={styles.areaBar}
                  />
                  <p className={styles.statHint}>
                    {[
                      trans("contentInsights.areaLine", { posts: area.posts }),
                      ...area.top_subcategories.map((sub) => name("subcategory", sub)),
                    ].join(" · ")}
                  </p>
                  <div className={styles.examples}>
                    {area.example_item_ids.map((id, index) => (
                      <a
                        key={id}
                        href={`#post-${id}`}
                        className={styles.exampleChip}
                        aria-label={trans("contentInsights.example", { n: index + 1 })}
                      >
                        {index + 1}
                      </a>
                    ))}
                    {area.example_item_ids.length > 0 && (
                      <span className={styles.statHint}>{trans("contentInsights.examples")}</span>
                    )}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        ) : (
          <p className={common.mutedText}>{trans("contentInsights.noAreas")}</p>
        )}
      </section>

      <Card>
        <CardHeader className={styles.postsHead}>
          <CardTitle className={common.cardTitle}>
            <h2>{trans("contentInsights.postsTitle")}</h2>
          </CardTitle>
          <div
            className={styles.filters}
            role="group"
            aria-label={trans("contentInsights.filtersLabel")}
          >
            {FILTERS.map((value) => (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={filter === value ? "default" : "outline"}
                aria-pressed={filter === value}
                onClick={() => {
                  setFilter(value);
                  setOffset(0);
                }}
              >
                {trans(`contentInsights.filters.${value}`, { count: page?.counts[value] ?? 0 })}
              </Button>
            ))}
          </div>
        </CardHeader>
        <CardContent className={common.stackSmall}>
          {posts.error ? (
            <ErrorScreen error={posts.error} onRetry={() => void loadPosts(filter, offset)} />
          ) : !page ? (
            <Skeleton className={styles.tableLoading} />
          ) : page.items.length === 0 ? (
            <p className={common.mutedText}>{trans("contentInsights.noPosts")}</p>
          ) : (
            <div className={styles.tableWrap}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th aria-hidden />
                    <th>{trans("contentInsights.columns.post")}</th>
                    <th>{trans("contentInsights.columns.topic")}</th>
                    <th>{trans("contentInsights.columns.score")}</th>
                    <th>{trans("contentInsights.columns.language")}</th>
                    <th>{trans("contentInsights.columns.paid")}</th>
                    <th>{trans("contentInsights.columns.intent")}</th>
                    <th>{trans("contentInsights.columns.format")}</th>
                    <th aria-hidden />
                  </tr>
                </thead>
                <tbody>
                  {page.items.map((post) => {
                    const platform = asPlatform(post.platform);
                    return (
                      <tr key={post.item_id} id={`post-${post.item_id}`}>
                        <td>
                          {platform && (
                            <PlatformIcon platform={platform} variant="tile" size="sm" />
                          )}
                        </td>
                        <td className={styles.postCell}>
                          {post.url ? (
                            <a
                              href={post.url}
                              target="_blank"
                              rel="noreferrer"
                              className={styles.postLink}
                            >
                              {post.caption_excerpt}
                              <ExternalLink
                                aria-label={trans("contentInsights.openPost")}
                                className={common.iconSmall}
                              />
                            </a>
                          ) : (
                            post.caption_excerpt
                          )}
                        </td>
                        <td>
                          {post.topic.source === "GATED" ? (
                            <Badge variant="secondary">{trans("contentInsights.cantTell")}</Badge>
                          ) : (
                            <div className={styles.topic}>
                              <span className={styles.topicName}>
                                {name("category", post.topic.category)}
                                {post.topic.source === "CREATOR" && (
                                  <Badge className={common.badgeSuccess}>
                                    {trans("contentInsights.yourFix")}
                                  </Badge>
                                )}
                              </span>
                              {post.topic.subcategory && (
                                <span className={styles.statHint}>
                                  {name("subcategory", post.topic.subcategory)}
                                </span>
                              )}
                            </div>
                          )}
                        </td>
                        <td className={styles.num}>
                          {post.topic.score == null
                            ? trans("contentInsights.notRead")
                            : post.topic.score.toFixed(2)}
                        </td>
                        <td>
                          {post.language
                            ? name("language", post.language)
                            : trans("contentInsights.notRead")}
                        </td>
                        <td>
                          <span className={styles.paid}>
                            {post.paid.value
                              ? name("commercial_intent", post.paid.value)
                              : trans("contentInsights.notRead")}
                            {post.paid.rule_decided && (
                              <Badge variant="outline">{trans("contentInsights.rule")}</Badge>
                            )}
                          </span>
                        </td>
                        <td>
                          {post.intent ? name("intent", post.intent) : trans("contentInsights.notRead")}
                        </td>
                        <td>
                          {post.formats?.length
                            ? post.formats.map((id) => name("editorial_format", id)).join(", ")
                            : trans("contentInsights.notRead")}
                        </td>
                        <td>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => setFixing(post)}
                          >
                            {trans("contentInsights.fix.action")}
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {page && page.hidden_failed > 0 && (
            <p className={common.hint}>
              {trans("contentInsights.hiddenFailed", { count: page.hidden_failed })}
            </p>
          )}
          {page && page.total > PAGE && (
            <div className={mergeClassProp(common.row, styles.pager)}>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE))}
              >
                {trans("contentInsights.previous")}
              </Button>
              <span className={common.mutedText}>
                {trans("contentInsights.pageOf", {
                  from: offset + 1,
                  to: Math.min(offset + PAGE, page.total),
                  total: page.total,
                })}
              </span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={offset + PAGE >= page.total}
                onClick={() => setOffset(offset + PAGE)}
              >
                {trans("contentInsights.next")}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      <FixTopicDialog
        post={fixing}
        taxonomy={taxonomy.data}
        onClose={() => setFixing(null)}
        onSaved={() => {
          setFixing(null);
          refresh();
        }}
      />
    </div>
  );
}

export { ContentInsightsPage as Component };
