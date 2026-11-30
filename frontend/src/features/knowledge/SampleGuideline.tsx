import { Info } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { trans } from "@/i18n";
import type { KnowledgeAnswer, KnowledgeCitation } from "@/services/Knowledge/types";

import { isSampleGuidelinesEnabled } from "./flags";

import styles from "./SampleGuideline.module.scss";

// AI sample guidelines (behind VITE_RAG_SAMPLE_GUIDELINES_ENABLED): the label under an answer
// that cites one, and the marker on such a citation. Used by AnswerCard and KnowledgeChat.

/** The API's `disclaimer`, shown under the answer; nothing when no sample is cited. */
export function SampleGuidelineNote({ answer }: { answer: KnowledgeAnswer }) {
  if (!isSampleGuidelinesEnabled() || !answer.disclaimer) return null;
  return (
    <p className={styles.note} role="note" aria-label={trans("knowledge.answer.sampleNoteTitle")}>
      <Info className={styles.noteIcon} aria-hidden />
      <span>{answer.disclaimer}</span>
    </p>
  );
}

type SourceKind = KnowledgeCitation["source_kind"];

/** A citation or a B15 side-card document that is a sample guideline (and the flag is on). */
export const isSample = (item: { source_kind?: SourceKind }): boolean =>
  isSampleGuidelinesEnabled() && item.source_kind === "AI_SAMPLE_GUIDELINE";

/** "AI sample" on a source chip or a side-card document that is a sample guideline. */
export function SampleBadge({ item }: { item: { source_kind?: SourceKind } }) {
  if (!isSample(item)) return null;
  return (
    <Badge variant="outline" className={styles.badge} title={trans("knowledge.answer.sampleBadgeHint")}>
      {trans("knowledge.answer.sampleBadge")}
    </Badge>
  );
}
