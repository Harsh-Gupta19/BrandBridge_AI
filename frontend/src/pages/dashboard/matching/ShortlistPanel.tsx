import { CircleCheck, CircleX } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { ErrorScreen } from "@/components/ErrorScreen";
import { rupees } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import type { ShortlistCheck } from "@/services/Matching/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ShortlistPanel.module.scss";

/** E05: the selected creators' total ask against the campaign budget (checked by the API). */
export function ShortlistPanel({ campaignId, creatorIds }: { campaignId: string; creatorIds: string[] }) {
  const check = useApi(matchingService.shortlistCheck);
  return (
    <Card className={styles.panel}>
      <CardHeader>
        <CardTitle>{trans("matching.shortlist.title")}</CardTitle>
        <CardDescription>{trans("matching.shortlist.help")}</CardDescription>
      </CardHeader>
      <CardContent className={styles.body}>
        <p className={common.mutedText}>
          {trans("matching.shortlist.selected", { count: creatorIds.length })}
        </p>
        <Button
          disabled={!creatorIds.length || check.isLoading}
          onClick={() => void check.execute(campaignId, creatorIds)}
        >
          {check.isLoading && <Spinner aria-hidden />}
          {trans("matching.shortlist.check")}
        </Button>
        {check.error && <ErrorScreen error={check.error} />}
        {check.data && <ShortlistResult result={check.data} />}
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
