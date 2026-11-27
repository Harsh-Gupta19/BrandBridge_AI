import { Clock, Info } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef } from "react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { CONTENT_FORMATS, languageLabel, platformName } from "@/features/creators/setup/catalog";
import { formatDateTime } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { TranslationKey } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import type { ContentAnalysis, SocialAccount } from "@/services/Creators/types";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { ContentSummary } from "@/types/creatorAnalysis";
import { taxonomyNames, type TaxonomyKind } from "@/types/taxonomy";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { ShareBar } from "../ShareBar";

import styles from "./CreatorModelSummary.module.scss";

// The worker runs as a scheduled job (about every 5 minutes), so a slower poll is enough.
const POLL_MS = 15000;
// A request nobody has picked up after this long is shown as queued, not as "analysing".
const QUEUED_AFTER_MS = 5 * 60 * 1000;
/** The rows of "Posts that are paid" (v9 B04): every commercial intent except organic. */
const PAID_INTENTS = ["brand_sponsored", "affiliate_marketplace", "self_promotion"];
/** Compact mode (B13) shows the top few areas and languages. */
const COMPACT_ROWS = 3;

// Until GET /taxonomy answers (or for an id it does not know), show the id readably.
function readable(id: string) {
  return id.replace(/__/g, " › ").replace(/_/g, " ");
}

function Shares({
  title,
  empty,
  rows,
}: {
  title: TranslationKey;
  empty: TranslationKey;
  rows: { id: string; label: string; share: number }[];
}) {
  return (
    <section className={styles.outputGroup}>
      <h3 className={styles.groupHeading}>{trans(title)}</h3>
      {rows.length ? (
        rows.map((row) => <ShareBar key={row.id} label={row.label} share={row.share} />)
      ) : (
        <p className={styles.note}>{trans(empty)}</p>
      )}
    </section>
  );
}

/** "From 42 posts (30 Instagram, 12 YouTube) · 38 read · 4 too short to tell · updated …". */
function postsLine(summary: ContentSummary, accounts: SocialAccount[] | undefined) {
  const counted = (accounts ?? []).filter((account) => account.content_items_count > 0);
  const sum = counted.reduce((total, account) => total + account.content_items_count, 0);
  // The split is shown only when the accounts' post counts add up to the summary's total.
  const split =
    counted.length > 1 && sum === summary.posts.total
      ? trans("creatorModelSummary.platformSplit", {
          split: counted
            .map((account) => `${account.content_items_count} ${platformName(account.platform)}`)
            .join(", "),
        })
      : "";
  return trans("creatorModelSummary.postsLine", {
    total: summary.posts.total,
    split,
    read: summary.posts.completed,
    gated: summary.posts.gated,
    date: formatDateTime(summary.computed_at),
  });
}

export function CreatorModelSummary({
  creatorId,
  legacyAnalysis,
  accounts,
  compact = false,
  footer,
}: {
  creatorId: string;
  legacyAnalysis?: ContentAnalysis;
  /** The creator's connected accounts, for the per-platform post split. */
  accounts?: SocialAccount[];
  /** B13 "Content insights" card: areas and languages only, "Sync now" when out of date. */
  compact?: boolean;
  /** Extra content at the end of the card (B13 links). */
  footer?: ReactNode;
}) {
  const request = useApi((signal) => creatorService.getAnalysis(signal, creatorId));
  const taxonomy = useApi((signal) => taxonomyService.get(signal), { immediate: true });
  const names = useMemo(() => taxonomyNames(taxonomy.data), [taxonomy.data]);
  const { execute, reset } = request;
  // Ask the worker to analyse the posts; the answer is re-read right away to show the request.
  const runRequest = useApi((signal) => creatorService.requestAnalysis(signal, creatorId), {
    onSuccess: () => void execute(),
  });
  const requestRun = runRequest.execute;
  const requestedFor = useRef<string | null>(null);
  useEffect(() => {
    reset();
    void execute();
  }, [creatorId, execute, reset]);
  const status = request.data?.status;
  const run = request.data?.run ?? null;
  const runOpen = Boolean(run && !run.completed_at);
  // The analyser runs as a separate worker; when it is not running the request just waits.
  const queued = runOpen && run !== null && Date.now() - new Date(run.requested_at).getTime() > QUEUED_AFTER_MS;
  const outdated = status === "pending" || status === "stale";
  // Nothing to analyse: the run request (or the last run) found no posts. No polling then.
  const askedNoPosts =
    runRequest.data?.creator_id === creatorId && runRequest.data.status === "no_posts";
  const noPosts = outdated && !runOpen && (askedNoPosts || run?.outcome === "no_posts");
  // Arriving on this step with posts nobody has analysed yet asks for a run, once per creator.
  useEffect(() => {
    if (!outdated || runOpen || requestedFor.current === creatorId) return;
    requestedFor.current = creatorId;
    void requestRun();
  }, [outdated, runOpen, creatorId, requestRun]);
  // While a run is open, or the summary is behind the posts with no finished run, re-read.
  useEffect(() => {
    if (request.error || !outdated || noPosts || (run && !runOpen)) return;
    const timer = window.setInterval(() => void execute(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [outdated, noPosts, run, runOpen, request.error, execute]);
  if (status === "disabled") return null;

  const summary = request.data?.summary;
  const models = request.data?.models ?? [];
  const runFailed = outdated && !runOpen && run?.outcome === "failed";
  const preview = models.some((model) => model.status === "candidate");
  // The analysis as a whole: false while any model is a candidate or there are too few posts.
  const notForMatching = request.data ? !request.data.usable_for_matching : false;
  const label = (kind: TaxonomyKind, id: string) => names[kind]?.[id] ?? readable(id);

  // "Food & cooking · 16 posts ▬▬ 42%": the content areas, with their post counts.
  const areaRows = summary
    ? summary.content_areas.map((id) => {
        const share = summary.category_shares[id] ?? 0;
        const posts = Math.round(share * summary.posts.completed);
        return {
          id,
          share,
          posts,
          label: trans("creatorModelSummary.areaLabel", { name: label("category", id), posts }),
        };
      })
    : [];
  const belowRule = summary
    ? Math.max(0, summary.posts.completed - areaRows.reduce((total, row) => total + row.posts, 0))
    : 0;
  const languageRows = summary
    ? Object.entries(summary.language_shares)
        .sort(([, a], [, b]) => b - a)
        .map(([id, share]) => ({ id, share, label: label("language", id) }))
    : [];
  const paidRows = summary
    ? PAID_INTENTS.filter((id) => (summary.commercial_shares[id] ?? 0) > 0).map((id) => ({
        id,
        share: summary.commercial_shares[id],
        label: label("commercial_intent", id),
      }))
    : [];

  return (
    <Card className={mergeClassProp(styles.root, compact && styles.rootCompact)}>
      <CardHeader className={styles.header}>
        <CardTitle className={common.cardTitle}>
          <h2>
            {trans(compact ? "creatorModelSummary.compactTitle" : "creatorModelSummary.areas")}
          </h2>
        </CardTitle>
        {(preview || notForMatching) && request.data && (
          <div className={styles.badges}>
            {preview && (
              <Badge className={common.badgeWarning}>{trans("creatorModelSummary.previewBadge")}</Badge>
            )}
            {notForMatching && (
              <Badge variant="secondary">{trans("creatorModelSummary.notForMatching")}</Badge>
            )}
          </div>
        )}
        {summary && <CardDescription>{postsLine(summary, accounts)}</CardDescription>}
      </CardHeader>
      <CardContent className={styles.body}>
        {!compact && <p className={styles.note}>{trans("creatorModelSummary.note")}</p>}
        {request.error ? (
          <ErrorScreen error={request.error} onRetry={() => void execute()} />
        ) : !request.data ? (
          <Skeleton className={styles.loading} />
        ) : (
          <>
            {runOpen && !queued && (
              <p role="status" className={styles.analysing}>
                <Spinner aria-hidden />
                {trans("creatorModelSummary.analysing")}
              </p>
            )}
            {queued && (
              <p role="status" className={styles.analysing}>
                <Clock aria-hidden className={mergeClassProp(common.icon, common.iconMuted)} />
                {trans("creatorModelSummary.queued")}
              </p>
            )}
            {runFailed && <p role="status">{trans("creatorModelSummary.runFailed")}</p>}
            {noPosts && !summary && (
              <Alert className={common.calloutMuted} role="status">
                <Info aria-hidden />
                <AlertTitle>{trans("creatorModelSummary.noPostsTitle")}</AlertTitle>
                <AlertDescription>{trans("creatorModelSummary.noPostsBody")}</AlertDescription>
              </Alert>
            )}
            {status === "pending" && !runOpen && !runFailed && !noPosts && (
              <p role="status">{trans("creatorModelSummary.pending")}</p>
            )}
            {status === "stale" &&
              !runOpen &&
              (request.data.stale_reasons.length
                ? request.data.stale_reasons
                : (["correction_not_applied"] as const)
              ).map((reason) => (
                <p key={reason} role="status" className={compact ? styles.staleBanner : undefined}>
                  {trans(`creatorModelSummary.stale.${reason}`)}
                </p>
              ))}
            {summary && (
              <>
                {!summary.sufficient_support && (
                  <Alert className={common.calloutMuted}>
                    <AlertDescription>{trans("creatorModelSummary.fewPosts")}</AlertDescription>
                  </Alert>
                )}
                <div className={styles.mixes}>
                  <section className={styles.outputGroup}>
                    <h3 className={styles.groupHeading}>
                      {trans(compact ? "creatorModelSummary.compactAreas" : "creatorModelSummary.contentGroup")}
                    </h3>
                    {areaRows.length ? (
                      (compact ? areaRows.slice(0, COMPACT_ROWS) : areaRows).map((row) => (
                        <ShareBar key={row.id} label={row.label} share={row.share} />
                      ))
                    ) : (
                      <p className={styles.note}>{trans("creatorModelSummary.noAreas")}</p>
                    )}
                    {!compact && (
                      <p className={styles.note}>
                        {belowRule === 1
                          ? trans("creatorModelSummary.areaRuleOne")
                          : trans("creatorModelSummary.areaRule", { below: belowRule })}
                      </p>
                    )}
                  </section>
                  <div className={styles.stackedMixes}>
                    <Shares
                      title="creatorModelSummary.languageGroup"
                      empty="creatorModelSummary.noLanguages"
                      rows={compact ? languageRows.slice(0, COMPACT_ROWS) : languageRows}
                    />
                    {!compact && (
                      <Shares
                        title="creatorModelSummary.paidGroup"
                        empty="creatorModelSummary.noPaid"
                        rows={paidRows}
                      />
                    )}
                  </div>
                </div>
                {!compact && summary.sponsored_share != null && (
                  <p className={mergeClassProp(styles.note, styles.sponsored)}>
                    {trans("creatorModelSummary.sponsored", {
                      percent: Math.round(summary.sponsored_share * 100),
                    })}
                  </p>
                )}
              </>
            )}
          </>
        )}
        {!compact &&
          legacyAnalysis &&
          legacyAnalysis.topics.length +
            legacyAnalysis.detected_formats.length +
            legacyAnalysis.languages.length >
            0 && (
            <details className={styles.postDetails}>
              <summary>{trans("creatorModelSummary.details")}</summary>
              <div className={styles.mixes}>
                <section>
                  <h4 className={styles.heading}>{trans("creatorModelSummary.hashtags")}</h4>
                  {legacyAnalysis.topics.map((topic) => (
                    <ShareBar key={topic.label} label={topic.label} share={topic.share} />
                  ))}
                </section>
                <section>
                  <h4 className={styles.heading}>{trans("creatorModelSummary.platformFormats")}</h4>
                  {legacyAnalysis.detected_formats.map((format) => {
                    const catalog = CONTENT_FORMATS.find((entry) => entry.format === format.format);
                    return (
                      <p key={format.format}>
                        {catalog ? trans(catalog.labelKey) : format.format} · {format.seen}
                      </p>
                    );
                  })}
                </section>
                <section>
                  <h4 className={styles.heading}>
                    {trans("creatorModelSummary.providerLanguages")}
                  </h4>
                  <p className={styles.note}>{trans("creatorModelSummary.providerNote")}</p>
                  {legacyAnalysis.languages.map((language) => (
                    <ShareBar
                      key={language.code}
                      label={languageLabel(language.code)}
                      share={language.share}
                    />
                  ))}
                </section>
              </div>
            </details>
          )}
        {!compact && <p className={styles.note}>{trans("creatorModelSummary.denominator")}</p>}
        <div className={styles.actions}>
          {/* Compact (B13): "Sync now" only when the summary is behind the posts. */}
          {(!compact || (outdated && !runOpen)) && (
            <Button
              type="button"
              variant="outline"
              size={compact ? "sm" : "default"}
              disabled={request.isLoading || runRequest.isLoading}
              onClick={() => void (outdated && !runOpen ? requestRun() : execute())}
            >
              {trans(compact ? "creatorModelSummary.syncNow" : "creatorModelSummary.refresh")}
            </Button>
          )}
          {footer}
        </div>
      </CardContent>
    </Card>
  );
}
