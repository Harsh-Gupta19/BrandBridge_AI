import { RefreshCw, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { InfoNotes } from "@/features/matching/InfoNotes";
import { ScoreTrio } from "@/features/matching/ScoreTrio";
import { ruleName } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import type { OpportunitySection } from "@/services/Matching/types";
import common from "@/common.module.scss";

import styles from "./OpportunitiesSections.module.scss";

/** B11 from the creator's stored matches: Recommended, Worth a look and Not shown (counts by rule only). */
export function OpportunitiesSections() {
  const feed = useApi(matchingService.opportunities);
  const refresh = useApi(matchingService.refreshOpportunities, {
    onSuccess: () => void feed.execute(0),
  });
  const { execute } = feed;
  useEffect(() => {
    void execute(0);
  }, [execute]);

  if (feed.error) return <ErrorScreen error={feed.error} onRetry={() => void execute(0)} />;
  if (!feed.data) return <PageLoader />;
  const data = feed.data;
  const staleness = data.staleness;
  const notGenerated = staleness?.reasons.includes("not_generated") ?? false;
  const notShown = Object.entries(data.not_shown);

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("opportunities.title")}</h1>
        <p className={common.pageDescription}>{trans("opportunities.description")}</p>
      </header>
      {(staleness?.stale || refresh.isLoading) && (
        <Alert>
          <TriangleAlert aria-hidden />
          <AlertDescription className={styles.staleRow}>
            <span>
              {trans(notGenerated ? "matching.opportunities.notGenerated" : "matching.opportunities.stale")}
            </span>
            <Button size="sm" disabled={refresh.isLoading} onClick={() => void refresh.execute()}>
              {refresh.isLoading ? <Spinner aria-hidden /> : <RefreshCw aria-hidden />}
              {trans(notGenerated ? "matching.opportunities.find" : "matching.refresh")}
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {refresh.error && <ErrorScreen error={refresh.error} />}

      <Section title={trans("matching.opportunities.recommended")} rows={data.recommended} />
      <Section
        title={trans("matching.opportunities.worthALook")}
        description={trans("matching.opportunities.worthHelp")}
        rows={data.worth_a_look}
      />
      {notShown.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>{trans("matching.opportunities.notShown")}</CardTitle>
            <CardDescription>{trans("matching.opportunities.notShownHelp")}</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className={styles.notShown}>
              {notShown.map(([rule, count]) => (
                <li key={rule}>{trans("matching.opportunities.notShownRow", { rule: ruleName(rule), count })}</li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function Section({
  title,
  description,
  rows,
}: {
  title: string;
  description?: string;
  rows: OpportunitySection[];
}) {
  return (
    <section className={styles.section} aria-label={title}>
      <h2 className={common.sectionHeading}>{title}</h2>
      {description && <p className={common.hint}>{description}</p>}
      {rows.length === 0 && <p className={common.mutedText}>{trans("matching.opportunities.empty")}</p>}
      {rows.map((row) => (
        <Card key={row.campaign_id}>
          <CardContent className={styles.row}>
            <div className={common.rowWrap}>
              <h3 className={styles.title}>{row.title}</h3>
              <Badge
                variant="outline"
                className={row.status === "eligible" ? common.badgeSuccess : common.badgeWarning}
              >
                {trans(`matching.status.${row.status}`)}
              </Badge>
            </div>
            <ScoreTrio creator={row.creator_side_score} overall={row.reciprocal_score} own />
            {row.review_reasons.length > 0 && (
              <ul className={styles.flags}>
                {row.review_reasons.map((flag) => (
                  <li key={`${flag.rule}-${flag.detail}`}>
                    <strong>{ruleName(flag.rule)}</strong>: {flag.detail}
                  </li>
                ))}
              </ul>
            )}
            <InfoNotes notes={row.info} />
            <Link className={common.link} to={paths.dashboard.match(row.campaign_id, row.creator_id)}>
              {trans("matching.opportunities.open")}
            </Link>
          </CardContent>
        </Card>
      ))}
    </section>
  );
}
