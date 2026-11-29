import { CircleCheck, ShieldCheck, Sparkles, WandSparkles } from "lucide-react";
import { useEffect } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { aiService } from "@/services/Ai/aiService";
import common from "@/common.module.scss";

import styles from "./AiCards.module.scss";

// A number as the sentence writes it: "4.7 %", "₹18,000", "top 19 %", "67 days" keep their unit.
const NUMBER = /(₹?\d[\d,]*(?:\.\d+)?\s?%?)/g;

/** The sentence with every number highlighted, as on the mock ("4.7 %", "₹18,000"). */
function Highlighted({ text }: { text: string }) {
  return (
    <p className={styles.sentence}>
      {text.split(NUMBER).map((part, index) =>
        index % 2 === 1 ? (
          <mark key={index} className={styles.number}>
            {part}
          </mark>
        ) : (
          part
        ),
      )}
    </p>
  );
}

/** E02 "The short answer" (screens v9/v10; B12 "Why this suits you" for the creator): one AI
 * sentence whose numbers were checked against the match's real figures. When the check failed or
 * the AI is off, the card is not shown at all and the evidence list below stands alone (the
 * mock's "evidence-only fallback"). The API shapes the facts for the caller's side. */
export function InASentence({
  campaignId,
  creatorId,
  reader = "brand",
}: {
  campaignId: string;
  creatorId: string;
  reader?: "brand" | "creator";
}) {
  const explanation = useApi(aiService.explanation);
  const { execute } = explanation;
  useEffect(() => {
    void execute(campaignId, creatorId);
  }, [execute, campaignId, creatorId]);
  const data = explanation.data;

  if (explanation.error || (data && data.source !== "ai")) return null;
  return (
    <Card>
      <CardHeader className={styles.sentenceHeader}>
        <CardTitle className={styles.title}>
          <Sparkles aria-hidden className={common.iconMuted} />
          {trans(reader === "creator" ? "ai.sentence.titleCreator" : "ai.sentence.title")}
        </CardTitle>
        <Badge variant="outline" className={styles.aiBadge}>
          <WandSparkles aria-hidden />
          {trans("ai.sentence.badge")}
        </Badge>
      </CardHeader>
      <CardContent className={common.stack}>
        {!data ? (
          <div className={common.stackSmall} aria-label={trans("ai.sentence.loading")}>
            <Skeleton className={styles.lineSkeleton} />
            <Skeleton className={styles.lineSkeletonShort} />
          </div>
        ) : (
          <>
            <Highlighted text={data.summary} />
            <p className={common.rowWrap}>
              <Badge variant="outline" className={common.badgeSuccess}>
                <CircleCheck aria-hidden />
                {trans("ai.sentence.checked", { count: data.numbers_checked })}
              </Badge>
              <span className={common.hint}>{trans("ai.sentence.checkedHint")}</span>
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}

/** E02 right column (screens v8): what happens when a number in the sentence does not check out. */
export function NumberCheckNote() {
  return (
    <Card className={styles.note}>
      <CardContent className={styles.noteRow}>
        <ShieldCheck aria-hidden className={common.iconMuted} />
        <div className={common.stackTight}>
          <p className={styles.noteTitle}>{trans("ai.sentence.noteTitle")}</p>
          <p className={common.mutedText}>{trans("ai.sentence.noteBody")}</p>
        </div>
      </CardContent>
    </Card>
  );
}
