import { useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { searchService } from "@/services/Search/searchService";
import common from "@/common.module.scss";

import { OpportunitiesSections } from "./OpportunitiesSections";

import styles from "./OpportunitiesPage.module.scss";

const plainReason = (reason: string) => reason.replace(/^[A-Z_]+:\s*/, "");

/** B11. With VITE_MATCHING_V2_ENABLED the stored Matching v3.1 sections; otherwise today's list. */
export function OpportunitiesPage() {
  return isMatchingV2Enabled() ? <OpportunitiesSections /> : <OpportunitiesToday />;
}

function OpportunitiesToday() {
  const [params, setParams] = useSearchParams();
  const requested = Number(params.get("offset") ?? 0);
  const offset = Number.isInteger(requested) ? Math.max(0, Math.min(1000, requested)) : 0;
  const results = useApi(searchService.opportunities);
  const { execute, reset } = results;
  useEffect(() => {
    reset();
    void execute(offset);
  }, [offset, execute, reset]);
  const changePage = (next: number) => setParams(next ? { offset: String(next) } : {});

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("opportunities.title")}</h1>
        <p className={common.pageDescription}>{trans("opportunities.description")}</p>
      </header>
      <div className={styles.actions}>
        <Button variant="outline" disabled={results.isLoading} onClick={() => void execute(offset)}>
          {results.isLoading && <Spinner aria-hidden />}
          {trans("opportunities.refresh")}
        </Button>
        <Link className={common.link} to={paths.dashboard.creatorPortal}>
          {trans("opportunities.profile")}
        </Link>
      </div>
      {results.error ? (
        <ErrorScreen error={results.error} onRetry={() => void execute(offset)} />
      ) : (
        <section className={styles.results} aria-live="polite" aria-busy={results.isLoading}>
          {results.isLoading && <p>{trans("opportunities.loading")}</p>}
          {results.data && !results.isLoading && (
            <>
              <p>{trans("opportunities.count", { count: results.data.total })}</p>
              <p className={common.hint}>{trans("opportunities.fitHelp")}</p>
              {results.data.items.length === 0 && <p>{trans("opportunities.empty")}</p>}
              {results.data.items.map((item) => (
                <Card key={item.campaign_id}>
                  <CardContent className={styles.campaign}>
                    <Badge variant="outline">
                      {trans(
                        item.eligibility === "PASS"
                          ? "opportunities.eligible"
                          : "opportunities.review",
                      )}
                    </Badge>
                    <h2 className={common.sectionHeading}>{item.title}</h2>
                    {item.brief_excerpt && <p className={common.mutedText}>{item.brief_excerpt}</p>}
                    <dl className={styles.scores}>
                      {(
                        [
                          ["opportunities.overall", item.reciprocal_score],
                          ["opportunities.creatorFit", item.creator_side_score],
                          ["opportunities.brandFit", item.brand_side_score],
                        ] as const
                      ).map(([label, score]) => (
                        <div key={label}>
                          <dt>{trans(label)}</dt>
                          <dd>{score.toFixed(2)}</dd>
                        </div>
                      ))}
                    </dl>
                    {item.review_flags.length > 0 && (
                      <ul>
                        {item.review_flags.map((flag) => (
                          <li key={flag}>{plainReason(flag)}</li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>
              ))}
              <div className={styles.actions}>
                {offset > 0 && (
                  <Button variant="outline" onClick={() => changePage(Math.max(0, offset - 10))}>
                    {trans("search.previous")}
                  </Button>
                )}
                {offset + 10 < results.data.total && offset < 1000 && (
                  <Button variant="outline" onClick={() => changePage(offset + 10)}>
                    {trans("search.next")}
                  </Button>
                )}
              </div>
              {(results.data.excluded.length > 0 ||
                results.data.creator_gate_excluded.length > 0) && (
                <details className={styles.exclusions}>
                  <summary>{trans("opportunities.excluded")}</summary>
                  <ul>
                    {results.data.excluded.map((item) => (
                      <li key={item.campaign_id}>
                        <strong>{item.title}</strong>: {item.reasons.map(plainReason).join("; ")}
                      </li>
                    ))}
                    {results.data.creator_gate_excluded.map((item) => (
                      <li key={item.campaign_id}>
                        <strong>{item.title}</strong>: {trans("opportunities.lowFit")}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}

export { OpportunitiesPage as Component };
