import { Sparkles } from "lucide-react";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { aiService } from "@/services/Ai/aiService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./AiCards.module.scss";

/** "Why this match?" on E02 / B12: a short text from the stored match. The API checks every
 * number against the match data and falls back to a plain template; the note says when. */
export function WhyThisMatch({ campaignId, creatorId }: { campaignId: string; creatorId: string }) {
  const explanation = useApi(aiService.explanation);
  const { execute } = explanation;
  useEffect(() => {
    void execute(campaignId, creatorId);
  }, [execute, campaignId, creatorId]);
  const data = explanation.data;

  return (
    <Card>
      <CardHeader>
        <CardTitle className={styles.title}>
          <Sparkles aria-hidden className={common.iconSmall} />
          {trans("ai.why.title")}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stack}>
        {explanation.isLoading && (
          <p className={mergeClassProp(common.row, common.mutedText)}>
            <Spinner />
            {trans("ai.why.loading")}
          </p>
        )}
        {explanation.error && !explanation.isLoading && (
          <div className={common.rowWrap}>
            <p className={common.mutedText}>{trans("ai.why.error")}</p>
            <Button variant="outline" size="sm" onClick={() => void execute(campaignId, creatorId)}>
              {trans("ai.why.retry")}
            </Button>
          </div>
        )}
        {data && !explanation.isLoading && (
          <>
            <p className={styles.summary}>{data.summary}</p>
            <div className={styles.lists}>
              {data.strengths.length > 0 && (
                <div className={common.stackTight}>
                  <p className={common.eyebrow}>{trans("ai.why.strengths")}</p>
                  <ul className={styles.points}>
                    {data.strengths.map((point) => (
                      <li key={point}>{point}</li>
                    ))}
                  </ul>
                </div>
              )}
              {data.watch_outs.length > 0 && (
                <div className={common.stackTight}>
                  <p className={common.eyebrow}>{trans("ai.why.watchOuts")}</p>
                  <ul className={styles.points}>
                    {data.watch_outs.map((point) => (
                      <li key={point}>{point}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <p className={common.hint}>{data.source === "ai" ? trans("ai.why.byAi") : data.note}</p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
