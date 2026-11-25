import { Lightbulb } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ruleName } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CampaignExclusionsPage.module.scss";

/** E03: who was left out (FAIL) or flagged (REVIEW), by rule, with the recovery suggestion. */
export function CampaignExclusionsPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const rule = params.get("rule") ?? undefined;
  const outcome = (params.get("outcome") as "FAIL" | "REVIEW" | null) ?? undefined;
  const page = useApi(matchingService.exclusions);
  const { execute } = page;
  useEffect(() => {
    void execute(id, { rule, outcome });
  }, [execute, id, rule, outcome]);

  if (page.error) return <ErrorScreen error={page.error} onRetry={() => void execute(id, {})} />;
  if (!page.data) return <PageLoader />;
  const data = page.data;
  const rules = Object.entries(data.counts);
  const pick = (nextRule?: string, nextOutcome?: string) => {
    const next = new URLSearchParams();
    if (nextRule) next.set("rule", nextRule);
    if (nextOutcome) next.set("outcome", nextOutcome);
    setParams(next);
  };

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("matching.exclusions.title")}</h1>
        <p className={common.pageDescription}>{trans("matching.exclusions.description")}</p>
        <div className={common.rowWrap}>
          <Link className={common.link} to={paths.dashboard.campaignRecommendations(id)}>
            {trans("matching.exclusions.backToList")}
          </Link>
          <Link className={common.link} to={paths.dashboard.newCampaign.review(id)}>
            {trans("matching.exclusions.editRequirements")}
          </Link>
        </div>
      </header>

      {data.suggestion && (
        <Card className={styles.suggestion}>
          <CardHeader>
            <CardTitle className={styles.suggestionTitle}>
              <Lightbulb aria-hidden />
              {trans("matching.exclusions.suggestion")}
            </CardTitle>
            <CardDescription>{data.suggestion.change}</CardDescription>
          </CardHeader>
        </Card>
      )}

      {rules.length === 0 ? (
        <p>{trans("matching.exclusions.empty")}</p>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{trans("matching.exclusions.counts")}</CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{trans("matching.exclusions.rule")}</TableHead>
                  <TableHead>{trans("matching.exclusions.fail")}</TableHead>
                  <TableHead>{trans("matching.exclusions.review")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rules.map(([code, counts]) => (
                  <TableRow key={code}>
                    <TableCell>
                      <button type="button" className={common.link} onClick={() => pick(code)}>
                        {ruleName(code)}
                      </button>
                    </TableCell>
                    <TableCell>
                      <button type="button" className={styles.count} onClick={() => pick(code, "FAIL")}>
                        {counts.FAIL ?? 0}
                      </button>
                    </TableCell>
                    <TableCell>
                      <button
                        type="button"
                        className={styles.count}
                        onClick={() => pick(code, "REVIEW")}
                      >
                        {counts.REVIEW ?? 0}
                      </button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {(rule || outcome) && (
        <p className={common.hint}>
          {[rule && ruleName(rule), outcome && trans(outcome === "FAIL"
            ? "matching.exclusions.fail" : "matching.exclusions.review")]
            .filter(Boolean)
            .join(" · ")}{" "}
          <button type="button" className={common.link} onClick={() => pick()}>
            {trans("matching.exclusions.ruleAll")}
          </button>
        </p>
      )}
      <ul className={styles.items}>
        {data.items.map((item) => (
          <li key={`${item.creator_id}-${item.rule}-${item.outcome}`} className={styles.item}>
            <Badge
              variant="outline"
              className={item.outcome === "FAIL" ? styles.fail : common.badgeWarning}
            >
              {trans(item.outcome === "FAIL" ? "matching.exclusions.fail" : "matching.exclusions.review")}
            </Badge>
            <strong>{item.creator_name ?? item.creator_id}</strong>
            <span className={mergeClassProp(common.mutedText, styles.itemReason)}>
              {ruleName(item.rule)}: {item.detail}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export { CampaignExclusionsPage as Component };
