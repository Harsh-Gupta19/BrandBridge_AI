import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ScorePill.module.scss";

// One score as a short bar with its number, used on E01 and E02.
export function ScorePill({
  label,
  value,
  emphasis,
}: {
  label: string;
  value: number | null;
  emphasis?: boolean;
}) {
  const percent = value === null ? 0 : Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <span
      className={mergeClassProp(styles.pill, emphasis && styles.pillEmphasis)}
      aria-label={trans("discovery.scoreLabel", {
        label,
        value: value === null ? "—" : value.toFixed(2),
      })}
    >
      <span className={styles.label}>{label}</span>
      <span className={styles.bar} aria-hidden>
        <span className={styles.fill} style={{ width: `${percent}%` }} />
      </span>
      <span className={styles.value}>{value === null ? "—" : value.toFixed(2)}</span>
    </span>
  );
}
