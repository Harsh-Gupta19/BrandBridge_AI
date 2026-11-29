import { ListChecks, WandSparkles } from "lucide-react";
import { useEffect } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { aiService } from "@/services/Ai/aiService";
import common from "@/common.module.scss";

import styles from "./AiCards.module.scss";

/** B12 "The brief in short": a few AI points about the campaign's brief, every number checked
 * against the brief and the terms. Shown above the brief, which stays word for word; when the AI
 * is off, failed or a number did not check out, the card is not shown and the brief stands alone. */
export function BriefInShort({ campaignId, creatorId }: { campaignId: string; creatorId: string }) {
  const summary = useApi(aiService.briefSummary);
  const { execute } = summary;
  useEffect(() => {
    void execute(campaignId, creatorId);
  }, [execute, campaignId, creatorId]);
  const data = summary.data;

  if (summary.error || (data && (data.source !== "ai" || data.points.length === 0))) return null;
  return (
    <Card>
      <CardHeader className={styles.sentenceHeader}>
        <CardTitle className={styles.title}>
          <ListChecks aria-hidden className={common.iconMuted} />
          {trans("ai.briefInShort.title")}
        </CardTitle>
        <Badge variant="outline" className={styles.aiBadge}>
          <WandSparkles aria-hidden />
          {trans("ai.sentence.badge")}
        </Badge>
      </CardHeader>
      <CardContent className={common.stackTight}>
        {!data ? (
          <div className={common.stackSmall} aria-label={trans("ai.briefInShort.loading")}>
            <Skeleton className={styles.lineSkeleton} />
            <Skeleton className={styles.lineSkeletonShort} />
          </div>
        ) : (
          <>
            <ul className={styles.points}>
              {data.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
            <p className={common.hint}>{trans("ai.briefInShort.hint")}</p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
