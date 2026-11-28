import { barGeometry, f3 } from "../data/format";
import type { Interval } from "../data/types";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./MetricBar.module.scss";

interface MetricBarProps {
  value: number;
  ci?: Interval;
  lo?: number;
  hi?: number;
  emphasis?: boolean;
  muted?: boolean;
  label?: string;
  hideValue?: boolean;
}

// A metric on a 0–1 (or [lo, hi]) track with its 95% interval as a whisker.
export function MetricBar({
  value,
  ci,
  lo = 0,
  hi = 1,
  emphasis,
  muted,
  label,
  hideValue,
}: MetricBarProps) {
  const g = barGeometry(value, ci, lo, hi);
  return (
    <div className={styles.metric} aria-label={label}>
      <div className={styles.track}>
        <div
          className={mergeClassProp(
            styles.fill,
            emphasis && styles.fillChosen,
            muted && styles.fillMuted,
          )}
          style={{ width: `${g.width}%` }}
        />
        {g.whiskerLeft !== null && g.whiskerWidth !== null && (
          <div
            className={styles.whisker}
            style={{ left: `${g.whiskerLeft}%`, width: `${g.whiskerWidth}%` }}
          />
        )}
      </div>
      {!hideValue && <span className={styles.value}>{f3(value)}</span>}
    </div>
  );
}
