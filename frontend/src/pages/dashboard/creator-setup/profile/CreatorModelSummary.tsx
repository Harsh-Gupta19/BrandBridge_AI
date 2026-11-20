import { useEffect } from "react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";

import styles from "./CreatorModelSummary.module.scss";

export function CreatorModelSummary({ creatorId }: { creatorId: string }) {
  const request = useApi((signal) => creatorService.getAnalysis(signal, creatorId));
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
  return (
    <Card className={styles.root}>
      <CardHeader>
        <CardTitle>{trans("creatorModelSummary.title")}</CardTitle>
      </CardHeader>
      <CardContent className={styles.body}>
        <p className={styles.note}>{trans("creatorModelSummary.note")}</p>
        {request.error ? (
          <ErrorScreen error={request.error} onRetry={() => void execute()} />
        ) : !request.data ? (
          <Skeleton className={styles.loading} />
        ) : (
          <>
            {status === "pending" && <p>{trans("creatorModelSummary.pending")}</p>}
            {status === "stale" && <p role="status">{trans("creatorModelSummary.stale")}</p>}
            <div className={styles.mixes}>
              {(
                [
                  ["01", "category", "creatorModelSummary.category"],
                  ["03", "language_group", "creatorModelSummary.language"],
                  ["02", "commercial_intent", "creatorModelSummary.commercial"],
                ] as const
              ).map(([output, field, title]) => {
                const component = request.data?.summary?.outputs[output];
                const mix = component?.[field];
                return (
                  <section key={output}>
                    <h3 className={styles.heading}>{trans(title)}</h3>
                    <p className={styles.note}>
                      {trans("creatorModelSummary.coverage", {
                        completed: component?.completed_posts ?? 0,
                        total: component?.total_posts ?? 0,
                      })}
                    </p>
                    {mix?.labels.length ? (
                      mix.labels.map((label) => (
                        <div key={label.id} className={styles.labelRow}>
                          <span>{label.id.replace(/_/g, " ")}</span>
                          <small>
                            {trans("creatorModelSummary.count", {
                              count: label.count,
                              percent: (label.percentage ?? 0).toFixed(1),
                            })}
                          </small>
                          <div className={styles.track}>
                            <div
                              className={styles.fill}
                              style={{ width: `${label.percentage ?? 0}%` }}
                            />
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className={styles.note}>{trans("creatorModelSummary.unavailable")}</p>
                    )}
                  </section>
                );
              })}
            </div>
          </>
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
