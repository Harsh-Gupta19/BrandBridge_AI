import { Progress } from "@/components/ui/progress";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CompletenessBar.module.scss";

type CompletenessBarProps = {
  /** 0–1. */
  score: number;
  /** 0–1. A tick marks it; the bar turns green once the score reaches it. */
  threshold: number;
  label: string;
  className?: string;
};

// Profile completeness bar with the publish line marked. Used by the home hub and the setup rail.
export function CompletenessBar({ score, threshold, label, className }: CompletenessBarProps) {
  const percent = Math.round(score * 100);
  const reached = score >= threshold;

  return (
    <div className={mergeClassProp(styles.root, className)}>
      <Progress
        value={percent}
        aria-label={label}
        className={mergeClassProp(styles.bar, reached && styles.barReached)}
      />
      {/* The publish line is always 60%, so a fixed position places it. */}
      <span
        aria-hidden
        className={mergeClassProp(styles.publishLine, threshold !== 0.6 && styles.hidden)}
      />
    </div>
  );
}
