import { useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { searchService } from "@/services/Search/searchService";
import common from "@/common.module.scss";

import styles from "./OpportunitiesPage.module.scss";

const plainReason = (reason: string) => reason.replace(/^[A-Z_]+:\s*/, "");

export function OpportunitiesPage() {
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
        <h1 className={common.pageTitle}>{trans("opportunitySuggestions.title")}</h1>
        <p className={common.pageDescription}>{trans("opportunitySuggestions.description")}</p>
      </header>
      <div className={styles.actions}>
        <Button variant="outline" disabled={results.isLoading} onClick={() => void execute(offset)}>
          {results.isLoading && <Spinner aria-hidden />}
          {trans("opportunitySuggestions.refresh")}
        </Button>
        <Link className={common.link} to={paths.dashboard.creatorPortal}>
          {trans("opportunitySuggestions.profile")}
        </Link>
      </div>
      {results.error ? (
        <ErrorScreen error={results.error} onRetry={() => void execute(offset)} />
      ) : (
        <section className={styles.results} aria-live="polite" aria-busy={results.isLoading}>
          {results.isLoading && <p>{trans("opportunitySuggestions.loading")}</p>}
          {results.data && !results.isLoading && (
            <>
              <p>{trans("opportunitySuggestions.count", { count: results.data.total })}</p>
              <p className={common.hint}>{trans("opportunitySuggestions.fitHelp")}</p>
              {results.data.items.length === 0 && <p>{trans("opportunitySuggestions.empty")}</p>}
              {results.data.items.map((item) => (
                <Card key={item.campaign_id}>
                  <CardContent className={styles.campaign}>
                    <Badge variant="outline">
                      {trans(
                        item.eligibility === "PASS"
                          ? "opportunitySuggestions.eligible"
                          : "opportunitySuggestions.review",
                      )}
                    </Badge>
                    <h2 className={common.sectionHeading}>{item.title}</h2>
                    {item.brief_excerpt && <p className={common.mutedText}>{item.brief_excerpt}</p>}
                    <dl className={styles.scores}>
                      {(
                        [
                          ["opportunitySuggestions.overall", item.reciprocal_score],
                          ["opportunitySuggestions.creatorFit", item.creator_side_score],
                          ["opportunitySuggestions.brandFit", item.brand_side_score],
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
                  <summary>{trans("opportunitySuggestions.excluded")}</summary>
                  <ul>
                    {results.data.excluded.map((item) => (
                      <li key={item.campaign_id}>
                        <strong>{item.title}</strong>: {item.reasons.map(plainReason).join("; ")}
                      </li>
                    ))}
                    {results.data.creator_gate_excluded.map((item) => (
                      <li key={item.campaign_id}>
                        <strong>{item.title}</strong>: {trans("opportunitySuggestions.lowFit")}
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
