import { MessageSquareText, ShieldCheck } from "lucide-react";
import type { AxiosResponse } from "axios";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { Explanation } from "@/services/Recommendations/types";
import common from "@/common.module.scss";

import styles from "./ExplanationCard.module.scss";

// The grounded explanation (F9): two sentences whose numbers were checked against stored
// evidence, or the deterministic fallback when no provider is configured.
export function ExplanationCard({
  request,
  title,
}: {
  request: (signal: AbortSignal, force: boolean) => Promise<AxiosResponse<Explanation>>;
  /** The card's heading; "In plain words" unless the screen names it differently (E02). */
  title?: string;
}) {
  const explanation = useApi((signal, force: boolean = false) => request(signal, force), {
    immediate: true,
  });
  const e = explanation.data;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <MessageSquareText className={common.iconMuted} aria-hidden />
          {title ?? trans("explanation.title")}
        </CardTitle>
        <CardDescription>{trans("explanation.body")}</CardDescription>
      </CardHeader>
      <CardContent className={common.stack}>
        {explanation.isLoading && !e ? (
          <Skeleton className={styles.skeleton} />
        ) : explanation.error ? (
          <p className={common.hint}>{explanation.error.message}</p>
        ) : e ? (
          <>
            <p className={styles.text}>{e.text}</p>
            <p className={styles.proof}>
              <Badge
                className={e.status === "GENERATED" ? common.badgeSuccess : common.badgeWarning}
              >
                {e.status === "GENERATED"
                  ? trans("explanation.generated")
                  : trans("explanation.fallback")}
              </Badge>
              <ShieldCheck className={common.iconSuccess} aria-hidden />
              {trans("explanation.checked", { count: e.checked_numbers })}
              {e.model ? ` · ${e.model}` : ""}
            </p>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => void explanation.execute(true)}
            >
              {trans("explanation.regenerate")}
            </Button>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
