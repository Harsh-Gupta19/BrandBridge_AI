import { useEffect, useMemo } from "react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { CONTENT_FORMATS, languageLabel } from "@/features/creators/setup/catalog";
import { formatDateTime } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { TranslationKey } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { ContentAnalysis } from "@/services/Creators/types";
import type { LabelMix } from "@/types/creatorAnalysis";
import { taxonomyNames, type TaxonomyKind } from "@/types/taxonomy";

import { ShareBar } from "../ShareBar";

import styles from "./CreatorModelSummary.module.scss";

type Output = "01" | "02" | "03";
type MixField = "category" | "language_group" | "commercial_intent";
// Stored labels are taxonomy ids; names come from GET /taxonomy.
const FIELD_KIND: Record<MixField, TaxonomyKind> = {
  category: "category",
  language_group: "language",
  commercial_intent: "commercial_intent",
};

function readable(id: string) {
  return id.replace(/__/g, " › ").replace(/_/g, " ");
}
const groups: {
  output: Output;
  title: TranslationKey;
  fields: { field: MixField; title: TranslationKey; multiple?: boolean; bars?: boolean }[];
}[] = [
  {
    output: "01",
    title: "creatorModelSummary.contentGroup",
    fields: [{ field: "category", title: "creatorModelSummary.category", bars: true }],
  },
  {
    output: "03",
    title: "creatorModelSummary.languageGroup",
    fields: [{ field: "language_group", title: "creatorModelSummary.language", bars: true }],
  },
  {
    output: "02",
    title: "creatorModelSummary.commercialGroup",
    fields: [{ field: "commercial_intent", title: "creatorModelSummary.commercial", bars: true }],
  },
];

function Mix({
  mix,
  title,
  multiple,
  bars,
  names,
}: {
  mix?: LabelMix;
  title: TranslationKey;
  multiple?: boolean;
  bars?: boolean;
  names?: Record<string, string>;
}) {
  return (
    <section>
      <h4 className={styles.heading}>{trans(title)}</h4>
      {mix && (
        <p className={styles.note}>
          {trans("creatorModelSummary.observed", { count: mix.denominator })}
        </p>
      )}
      {mix?.labels.length ? (
        mix.labels.map((label) => (
          <div key={label.id} className={styles.labelRow}>
            <span>{names?.[label.id] ?? readable(label.id)}</span>
            <small>
              {trans("creatorModelSummary.count", {
                count: label.count,
                percent: (label.percentage ?? 0).toFixed(1),
              })}
            </small>
            {bars && (
              <div
                className={styles.track}
                role="progressbar"
                aria-label={names?.[label.id] ?? readable(label.id)}
                aria-valuenow={label.percentage ?? 0}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div
                  className={styles.fill}
                  style={{ width: `${Math.min(100, label.percentage ?? 0)}%` }}
                />
              </div>
            )}
          </div>
        ))
      ) : (
        <p className={styles.note}>
          {trans(
            mix && mix.denominator > 0
              ? "creatorModelSummary.noLabels"
              : "creatorModelSummary.unavailable",
          )}
        </p>
      )}
      {multiple && <p className={styles.note}>{trans("creatorModelSummary.overlapping")}</p>}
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
  useEffect(() => {
    reset();
    void execute();
  }, [creatorId, execute, reset]);
  const status = request.data?.status;
  useEffect(() => {
    if (request.error || (status !== "pending" && status !== "stale")) return;
    const timer = window.setInterval(() => void execute(), 5000);
    return () => window.clearInterval(timer);
  }, [status, request.error, execute]);
  if (status === "disabled") return null;
  const commercial = request.data?.summary?.outputs["02"];
  const sponsored = commercial?.high_band_sponsored;
  const total = request.data?.summary?.outputs["01"]?.total_posts;
  return (
    <Card className={styles.root}>
      <CardHeader>
        <CardTitle>
          <h2>{trans("creatorSetup.content.foundTitle")}</h2>
        </CardTitle>
        <CardDescription>
          {total != null &&
            trans("creatorSetup.content.foundDescription", {
              count: total,
              date: formatDateTime(request.data?.computed_at),
            })}
        </CardDescription>
      </CardHeader>
      <CardContent className={styles.body}>
        <p className={styles.note}>{trans("creatorModelSummary.note")}</p>
        {request.error ? (
          <ErrorScreen error={request.error} onRetry={() => void execute()} />
        ) : !request.data ? (
          <Skeleton className={styles.loading} />
        ) : (
          <>
            {status === "pending" && <p role="status">{trans("creatorModelSummary.pending")}</p>}
            {status === "stale" && <p role="status">{trans("creatorModelSummary.stale")}</p>}
            {groups.map((group) => {
              const component = request.data?.summary?.outputs[group.output];
              const counts = component?.status_counts;
              return (
                <section key={group.output} className={styles.outputGroup}>
                  <h3 className={styles.groupHeading}>{trans(group.title)}</h3>
                  <p className={styles.note}>
                    {trans("creatorModelSummary.coverage", {
                      completed: component?.completed_posts ?? 0,
                      total: component?.total_posts ?? 0,
                    })}
                  </p>
                  {counts && (
                    <p className={styles.note}>
                      {trans("creatorModelSummary.outcomes", {
                        pending: counts.pending ?? 0,
                        gated: counts.gated ?? 0,
                        failed: counts.failed ?? 0,
                      })}
                    </p>
                  )}
                  <div className={styles.mixes}>
                    {group.fields.map(({ field, title, multiple, bars }) => (
                      <Mix
                        key={field}
                        mix={component?.[field]}
                        title={title}
                        multiple={multiple}
                        bars={bars}
                        names={names[FIELD_KIND[field]]}
                      />
                    ))}
                  </div>
                </section>
              );
            })}
            {commercial?.confidence_bands && (
              <section>
                <h4 className={styles.heading}>{trans("creatorModelSummary.bands")}</h4>
                <p>
                  {trans("creatorModelSummary.high", {
                    count: commercial.confidence_bands.high ?? 0,
                  })}{" "}
                  ·{" "}
                  {trans("creatorModelSummary.medium", {
                    count: commercial.confidence_bands.medium ?? 0,
                  })}{" "}
                  ·{" "}
                  {trans("creatorModelSummary.low", {
                    count: commercial.confidence_bands.low ?? 0,
                  })}
                </p>
                {sponsored && (
                  <p className={styles.note}>
                    {trans("creatorModelSummary.sponsored", {
                      count: sponsored.count,
                      percent: (sponsored.percentage ?? 0).toFixed(1),
                    })}
                  </p>
                )}
              </section>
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
          disabled={request.isLoading}
          onClick={() => void execute()}
        >
          {trans("creatorModelSummary.refresh")}
        </Button>
      </CardContent>
    </Card>
  );
}
