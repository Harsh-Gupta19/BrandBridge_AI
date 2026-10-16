import { Circle, CircleCheck, CircleDashed } from "lucide-react";

import { CompletenessBar } from "@/components/CompletenessBar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { trans } from "@/i18n";
import common from "@/common.module.scss";

// Same look as the creator completeness meter: its styles are reused as they are.
import styles from "@/pages/dashboard/creator-setup/CompletenessMeter.module.scss";

export type CompletenessSectionState = "done" | "inProgress" | "notStarted";

export type CompletenessSectionItem = {
  key: string;
  title: string;
  /** What the section holds so far, or what it asks for. */
  summary: string;
  state: CompletenessSectionState;
  /** Share of the whole profile, 0–1; shown as "+35%" until the section is started. */
  weight: number;
};

type CompletenessCardProps = {
  title: string;
  /** 0–1, computed by the server. */
  score: number;
  /** 0–1. Publishing needs at least this. */
  threshold: number;
  sections: CompletenessSectionItem[];
};

const icons = {
  done: <CircleCheck className={common.iconSuccess} aria-hidden />,
  inProgress: <CircleDashed className={common.iconWarning} aria-hidden />,
  notStarted: <Circle className={common.iconMuted} aria-hidden />,
};

// Right rail of a setup screen: completeness, the bar with the publish line, and each section
// (Done / In progress / points it is worth). Creator and brand setup feed it their sections.
export function CompletenessCard({ title, score, threshold, sections }: CompletenessCardProps) {
  const percent = Math.round(score * 100);
  const thresholdPercent = Math.round(threshold * 100);

  return (
    <Card size="sm">
      <CardHeader className={styles.header}>
        <CardTitle className={styles.title}>{title}</CardTitle>
        <p className={styles.percent} aria-live="polite">
          {percent}%
        </p>
      </CardHeader>
      <CardContent className={common.stack}>
        <div className={common.stackTight}>
          <CompletenessBar score={score} threshold={threshold} label={title} />
          <p className={common.hint}>
            {score >= threshold
              ? trans("creatorSetup.meter.canPublish", { threshold: thresholdPercent })
              : trans("creatorSetup.meter.needs", {
                  threshold: thresholdPercent,
                  away: thresholdPercent - percent,
                })}
          </p>
        </div>
        <ul className={styles.sections}>
          {sections.map((section) => (
            <li key={section.key} className={styles.section}>
              <span className={styles.sectionIcon}>{icons[section.state]}</span>
              <span className={common.textColumn}>
                <span className={styles.sectionTitle}>{section.title}</span>
                <span className={styles.sectionSummary}>{section.summary}</span>
              </span>
              {section.state === "done" ? (
                <Badge className={common.badgeSuccess}>{trans("creatorSetup.meter.done")}</Badge>
              ) : section.state === "inProgress" ? (
                <Badge className={common.badgeWarning}>{trans("creatorSetup.meter.inProgress")}</Badge>
              ) : (
                <span className={common.hint}>
                  {trans("creatorSetup.meter.points", { points: Math.round(section.weight * 100) })}
                </span>
              )}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
