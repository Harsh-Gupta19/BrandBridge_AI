import { trans } from "@/i18n";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { percent } from "./format";
import styles from "./DualScore.module.scss";

// The two sides of a match, one bar each: the brand's side in the primary colour, the
// creator's side in the accent, both with their percentage.
export function DualScore({
  brand,
  creator,
  brandLabel,
  creatorLabel,
}: {
  brand: number | null;
  creator: number | null;
  brandLabel: string;
  creatorLabel: string;
}) {
  return (
    <div className={styles.dual}>
      <Side label={brandLabel} value={brand} tone="brand" />
      <Side label={creatorLabel} value={creator} tone="creator" />
    </div>
  );
}

function Side({
  label,
  value,
  tone,
}: {
  label: string;
  value: number | null;
  tone: "brand" | "creator";
}) {
  const width = value === null ? 0 : Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <span className={styles.side}>
      <span className={styles.sideLabel}>{label}</span>
      <span className={styles.bar} aria-hidden>
        <span
          className={mergeClassProp(styles.fill, tone === "creator" && styles.fillCreator)}
          style={{ width: `${width}%` }}
        />
      </span>
      <span className={mergeClassProp(common.numeric, styles.sideValue)}>{percent(value)}</span>
    </span>
  );
}

// The match itself: the reciprocal score as a percentage in a tinted badge.
export function MatchBadge({ value, large }: { value: number | null; large?: boolean }) {
  return (
    <span className={mergeClassProp(styles.match, large && styles.matchLarge)}>
      <span className={styles.matchValue}>{percent(value)}</span>
      <span className={styles.matchLabel}>{trans("discovery.matchLabel")}</span>
    </span>
  );
}
