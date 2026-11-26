import { ChevronRight } from "lucide-react";
import { Fragment } from "react";
import { Link } from "react-router-dom";

import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { initials, percent } from "./format";

import styles from "./MatchParts.module.scss";

// Small pieces shared by the Discover (E01–E05) and Opportunities (B11, B12, B16) screens.

export interface Crumb {
  label: string;
  to?: string;
}

/** "Campaigns › Millet Munchies › Discover": the last crumb is the current page. */
export function Crumbs({ items }: { items: Crumb[] }) {
  return (
    <nav aria-label={trans("matching.discover.breadcrumb")} className={styles.crumbs}>
      {items.map((item, index) => (
        <Fragment key={`${item.label}-${index}`}>
          {index > 0 && <ChevronRight aria-hidden className={styles.crumbIcon} />}
          {item.to && index < items.length - 1 ? (
            <Link to={item.to} className={styles.crumbLink}>
              {item.label}
            </Link>
          ) : (
            <span className={styles.crumbCurrent} aria-current="page">
              {item.label}
            </span>
          )}
        </Fragment>
      ))}
    </nav>
  );
}

/** "86 %" match in a soft pill, as the API stored Sr. */
export function MatchPill({ value, label = true, large = false }: { value: number | null | undefined; label?: boolean; large?: boolean }) {
  return (
    <span className={styles.matchBlock}>
      <span className={mergeClassProp(styles.matchPill, large && styles.matchPillLarge)}>{percent(value)}%</span>
      {label && <span className={styles.matchLabel}>{trans("matching.discover.matchWord")}</span>}
    </span>
  );
}

interface FitBarsProps {
  /** The reader's side first ("For you"), then the other side. */
  mine: number | null | undefined;
  theirs: number | null | undefined;
  mineLabel: string;
  theirsLabel: string;
}

/** Two short bars: fit for the reader and fit for the other side (Sb / Sc, 0–1). */
export function FitBars({ mine, theirs, mineLabel, theirsLabel }: FitBarsProps) {
  const rows = [
    { label: mineLabel, value: mine, bar: styles.barMine },
    { label: theirsLabel, value: theirs, bar: styles.barTheirs },
  ];
  return (
    <dl className={styles.fit}>
      {rows.map((row) => (
        <div key={row.label} className={styles.fitRow}>
          <dt className={styles.fitLabel}>{row.label}</dt>
          <dd className={styles.fitTrack}>
            <span className={mergeClassProp(styles.fitBar, row.bar)} style={{ width: `${Math.round((row.value ?? 0) * 100)}%` }} />
          </dd>
          <dd className={styles.fitValue}>{percent(row.value)}%</dd>
        </div>
      ))}
    </dl>
  );
}

/** A round avatar with the name's initials (no photos are stored for most profiles). */
export function InitialsAvatar({ name, tone = 0, square = false }: { name: string | null | undefined; tone?: number; square?: boolean }) {
  const tones = [styles.tone0, styles.tone1, styles.tone2, styles.tone3, styles.tone4];
  return (
    <span aria-hidden className={mergeClassProp(styles.avatar, square && styles.avatarSquare, tones[Math.abs(tone) % tones.length])}>
      {initials(name)}
    </span>
  );
}
