import { signed } from "../data/format";
import type { Interval } from "../data/types";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./GainChart.module.scss";

export interface GainSeries {
  key: string;
  label: string; // legend text
  tone: "muted" | "primary";
}

export interface GainRow {
  label: string;
  values: Record<string, { mean: number; ci: Interval }>; // by series key
}

const ROW_H = 44;
const LABEL_W = 210;
const VALUE_W = 140;
const WIDTH = 760;
const PLOT_W = WIDTH - LABEL_W - VALUE_W;

/** Signed gains with 95% intervals around a zero line, one row per arm, one marker per series. */
export function GainChart({
  rows,
  series,
  title,
  joiner = " → ",
}: {
  rows: GainRow[];
  series: GainSeries[];
  title: string;
  joiner?: string; // between the series' values in the value column ("→" for before → after)
}) {
  const ends = rows.flatMap((r) => Object.values(r.values).flatMap((v) => v.ci));
  const span = Math.max(0.02, ...ends.map(Math.abs)) * 1.15;
  const x = (v: number) => LABEL_W + ((v + span) / (2 * span)) * PLOT_W;
  const height = rows.length * ROW_H + 28;
  const offset = (i: number) => (i - (series.length - 1) / 2) * 12;

  return (
    <figure className={styles.root}>
      <figcaption className={styles.legend}>
        {series.map((s) => (
          <span key={s.key} className={styles.legendItem}>
            <span
              className={mergeClassProp(
                styles.swatch,
                s.tone === "primary" ? styles.swatchPrimary : styles.swatchMuted,
              )}
              aria-hidden
            />
            {s.label}
          </span>
        ))}
      </figcaption>
      <svg viewBox={`0 0 ${WIDTH} ${height}`} className={styles.svg} role="img" aria-label={title}>
        <line x1={x(0)} x2={x(0)} y1={4} y2={height - 22} className={styles.zero} />
        <text x={x(0)} y={height - 6} className={styles.axisLabel} textAnchor="middle">
          0
        </text>
        <text x={x(-span * 0.9)} y={height - 6} className={styles.axisLabel} textAnchor="middle">
          {signed(-span * 0.9)}
        </text>
        <text x={x(span * 0.9)} y={height - 6} className={styles.axisLabel} textAnchor="middle">
          {signed(span * 0.9)}
        </text>
        {rows.map((r, i) => {
          const cy = 8 + i * ROW_H + ROW_H / 2;
          return (
            <g key={r.label}>
              <text x={0} y={cy + 4} className={styles.rowLabel}>
                {r.label}
              </text>
              {series.map((s, k) => {
                const v = r.values[s.key];
                if (!v) return null;
                const y = cy + offset(k);
                const tone = s.tone === "primary" ? styles.markPrimary : styles.markMuted;
                return (
                  <g key={s.key} className={tone}>
                    <line
                      x1={x(v.ci[0])}
                      x2={x(v.ci[1])}
                      y1={y}
                      y2={y}
                      className={styles.whisker}
                    />
                    <circle cx={x(v.mean)} cy={y} r={4.5} className={styles.dot} />
                  </g>
                );
              })}
              <text x={WIDTH} y={cy + 4} className={styles.rowValue} textAnchor="end">
                {series
                  .map((s) => (r.values[s.key] ? signed(r.values[s.key].mean) : "–"))
                  .join(joiner)}
              </text>
            </g>
          );
        })}
      </svg>
    </figure>
  );
}
