import { FlaskConical, Info } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { CONTENT_FORMATS, languageLabel } from "@/features/creators/setup/catalog";
import { formatDateTime } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { TranslationKey } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import type { ContentAnalysis } from "@/services/Creators/types";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { ContentSummary } from "@/types/creatorAnalysis";
import { taxonomyNames, type TaxonomyKind } from "@/types/taxonomy";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { ShareBar } from "../ShareBar";

import styles from "./CreatorModelSummary.module.scss";

// The worker runs as a scheduled job (about every 5 minutes), so a slower poll is enough.
const POLL_MS = 15000;

// Until GET /taxonomy answers (or for an id it does not know), show the id readably.
function readable(id: string) {
  return id.replace(/__/g, " › ").replace(/_/g, " ");
}

type ShareField = "category_shares" | "language_shares" | "commercial_shares";
const SECTIONS: { field: ShareField; kind: TaxonomyKind; title: TranslationKey; empty: TranslationKey }[] = [
  {
    field: "category_shares",
    kind: "category",
    title: "creatorModelSummary.contentGroup",
    empty: "creatorModelSummary.noCategories",
  },
  {
    field: "language_shares",
    kind: "language",
    title: "creatorModelSummary.languageGroup",
    empty: "creatorModelSummary.noLanguages",
  },
  {
    field: "commercial_shares",
    kind: "commercial_intent",
    title: "creatorModelSummary.commercialGroup",
    empty: "creatorModelSummary.noCommercial",
  },
];

function Shares({
  summary,
  field,
  title,
  empty,
  names,
}: {
  summary: ContentSummary;
  field: ShareField;
  title: TranslationKey;
  empty: TranslationKey;
  names?: Record<string, string>;
}) {
  const shares = Object.entries(summary[field]).sort(([, a], [, b]) => b - a);
  return (
    <section className={styles.outputGroup}>
      <h3 className={styles.groupHeading}>{trans(title)}</h3>
      {shares.length ? (
        shares.map(([id, share]) => (
          <ShareBar key={id} label={names?.[id] ?? readable(id)} share={share} />
        ))
      ) : (
        <p className={styles.note}>{trans(empty)}</p>
      )}
    </section>
  );
}

export function CreatorModelSummary({
  creatorId,
  legacyAnalysis,
}: {
  creatorId: string;
  legacyAnalysis?: ContentAnalysis;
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
  const runFailed = outdated && !runOpen && run?.outcome === "failed";
  const preview = request.data?.models.some((model) => model.status === "candidate") ?? false;
  return (
    <Card className={styles.root}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>
          <h2>{trans("creatorSetup.content.foundTitle")}</h2>
        </CardTitle>
        {summary && (
          <CardDescription>
            {trans("creatorSetup.content.foundDescription", {
              count: summary.posts.total,
              date: formatDateTime(summary.computed_at),
            })}
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className={styles.body}>
        <p className={styles.note}>{trans("creatorModelSummary.note")}</p>
        {request.error ? (
          <ErrorScreen error={request.error} onRetry={() => void execute()} />
        ) : !request.data ? (
          <Skeleton className={styles.loading} />
        ) : (
          <>
            {preview && (
              <Alert className={common.calloutMuted} role="note">
                <FlaskConical aria-hidden />
                <AlertTitle>{trans("creatorModelSummary.previewTitle")}</AlertTitle>
                <AlertDescription>{trans("creatorModelSummary.previewBody")}</AlertDescription>
              </Alert>
            )}
            {runOpen && (
              <p role="status" className={styles.analysing}>
                <Spinner aria-hidden />
                {trans("creatorModelSummary.analysing")}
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
                <p key={reason} role="status">
                  {trans(`creatorModelSummary.stale.${reason}`)}
                </p>
              ))}
            {summary && (
              <>
                <p className={styles.note}>
                  {trans("creatorModelSummary.coverage", {
                    completed: summary.posts.completed,
                    total: summary.posts.total,
                  })}{" "}
                  {trans("creatorModelSummary.outcomes", {
                    pending: summary.posts.pending,
                    gated: summary.posts.gated,
                    failed: summary.posts.failed,
                  })}
                </p>
                {!summary.sufficient_support && (
                  <Alert className={common.calloutMuted}>
                    <Info aria-hidden />
                    <AlertDescription>{trans("creatorModelSummary.fewPosts")}</AlertDescription>
                  </Alert>
                )}
                <section className={styles.outputGroup}>
                  <h3 className={styles.groupHeading}>{trans("creatorModelSummary.areas")}</h3>
                  {summary.content_areas.length ? (
                    <div className={styles.areas}>
                      {summary.content_areas.map((id) => (
                        <Badge key={id} variant="secondary" className={styles.area}>
                          {names.category?.[id] ?? readable(id)}
                        </Badge>
                      ))}
                    </div>
                  ) : (
                    <p className={styles.note}>{trans("creatorModelSummary.noAreas")}</p>
                  )}
                </section>
                <div className={styles.mixes}>
                  {SECTIONS.map((section) => (
                    <Shares
                      key={section.field}
                      summary={summary}
                      field={section.field}
                      title={section.title}
                      empty={section.empty}
                      names={names[section.kind]}
                    />
                  ))}
                </div>
                {summary.sponsored_share != null && (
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
        {legacyAnalysis &&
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
        <p className={styles.note}>{trans("creatorModelSummary.denominator")}</p>
        <Button
          type="button"
          variant="outline"
          className={styles.refresh}
          disabled={request.isLoading || runRequest.isLoading}
          onClick={() => void (outdated && !runOpen ? requestRun() : execute())}
        >
          {trans("creatorModelSummary.refresh")}
        </Button>
      </CardContent>
    </Card>
  );
}
