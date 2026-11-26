import { CircleCheck, CircleX, Send } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { ErrorScreen } from "@/components/ErrorScreen";
import { percent, rupees, toneOf } from "@/features/matching/format";
import { InitialsAvatar } from "@/features/matching/MatchParts";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import type { RecommendationRow, ShortlistCheck } from "@/services/Matching/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ShortlistPanel.module.scss";

/** E01's "Shortlist" card: the ticked creators with their asks, the total at their card rates,
 * the API's check against the campaign budget, and Invite → E05 for the whole shortlist
 * (`invite`, which can include creators shortlisted from E02 / E04). */
export function ShortlistPanel({ campaignId, rows, invite = rows.map((row) => row.creator_id) }: {
  campaignId: string;
  rows: RecommendationRow[];
  invite?: string[];
}) {
  const check = useApi(matchingService.shortlistCheck);
  const ids = rows.map((row) => row.creator_id);
  const total = rows.reduce((sum, row) => sum + (row.price.ask ?? 0), 0);
  const unknown = rows.some((row) => row.price.ask == null);
  return (
    <Card className={styles.panel}>
      <CardHeader className={styles.header}>
        <CardTitle>{trans("matching.discover.shortlistTitle")}</CardTitle>
        <Badge variant="secondary" className={styles.count}>
          {trans("matching.discover.selected", { count: rows.length })}
        </Badge>
      </CardHeader>
      <CardContent className={styles.body}>
        {rows.length === 0 ? (
          <p className={common.hint}>{trans("matching.discover.shortlistEmpty")}</p>
        ) : (
          <ul className={styles.people}>
            {rows.map((row) => (
              <li key={row.creator_id} className={styles.person}>
                <InitialsAvatar name={row.creator_name} tone={toneOf(row.creator_id)} />
                <span className={styles.personText}>
                  <span className={styles.personName}>{row.creator_name ?? "—"}</span>
                  <span className={common.hint}>
                    {trans("matching.discover.rankMatch", {
                      rank: row.rank ?? "–",
                      match: percent(row.reciprocal_score),
                    })}
                  </span>
                </span>
                <span className={styles.personAsk}>{row.price.ask != null ? `₹${rupees(row.price.ask)}` : "–"}</span>
              </li>
            ))}
          </ul>
        )}
        <div className={styles.total}>
          <span>{trans("matching.discover.totalAtRates")}</span>
          <span className={styles.totalValue}>{unknown ? "–" : `₹${rupees(total)}`}</span>
        </div>
        <p className={common.hint}>{trans("matching.discover.totalHint")}</p>
        <Button variant="outline" disabled={!ids.length || check.isLoading} onClick={() => void check.execute(campaignId, ids)}>
          {check.isLoading && <Spinner aria-hidden />}
          {trans("matching.discover.checkTotal")}
        </Button>
        {check.error && <ErrorScreen error={check.error} />}
        {check.data && <ShortlistResult result={check.data} />}
        {invite.length > 0 ? (
          <Link to={paths.dashboard.campaignInvite(campaignId, invite)} className={buttonVariants()}>
            <Send aria-hidden />
            {trans("matching.discover.invite", { count: invite.length })}
          </Link>
        ) : (
          <Button disabled>
            <Send aria-hidden />
            {trans("matching.discover.invite", { count: 0 })}
          </Button>
        )}
        <p className={common.hint}>{trans("matching.stretchNote")}</p>
      </CardContent>
    </Card>
  );
}

export function ShortlistResult({ result }: { result: ShortlistCheck }) {
  const failing = result.band === "OVER_LIMIT";
  const verdict =
    result.band === "PRICE_UNKNOWN"
      ? trans("matching.shortlist.unknown", { count: result.unknown_creator_ids.length })
      : failing
        ? trans("matching.shortlist.fails", {
            amount: rupees((result.total_ask ?? 0) - (result.limit ?? 0)),
          })
        : result.band === "ABOVE_BUDGET"
          ? trans("matching.shortlist.above")
          : result.band === "WITHIN_BUDGET"
            ? trans("matching.shortlist.within")
            : "";
  return (
    <div
      role="status"
      className={mergeClassProp(styles.result, failing && styles.resultFailing)}
    >
      {failing ? <CircleX aria-hidden /> : <CircleCheck aria-hidden />}
      <div className={common.stackTight}>
        {result.total_ask != null && (
          <p>
            {result.budget != null
              ? trans("matching.shortlist.total", {
                  total: rupees(result.total_ask),
                  budget: rupees(result.budget),
                  limit: rupees(result.limit),
                })
              : trans("matching.shortlist.noBudget", { total: rupees(result.total_ask) })}
          </p>
        )}
        {verdict && <p>{verdict}</p>}
      </div>
    </div>
  );
}
