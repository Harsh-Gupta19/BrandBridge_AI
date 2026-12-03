import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./LineChart.module.scss";

export interface Series {
  name: string;
  values: (number | null)[];
  emphasis?: boolean;
  dashed?: boolean;
}

interface LineChartProps {
  /** One label per x position (e.g. "10%", "k = 5"); points are evenly spaced. */
  x: string[];
  series: Series[];
  label: string;
  yMin?: number;
  yMax?: number;
  yTicks?: number[];
  format?: (v: number) => string;
}

const W = 560;
const H = 240;
const PAD = { left: 44, right: 132, top: 14, bottom: 30 };

// A small line chart (our own SVG): evenly spaced x labels, a 0–1 style y axis, the series name
// written at the end of each line instead of a legend.
export function LineChart({
  x,
  series,
  label,
  yMin = 0,
  yMax = 1,
  yTicks = [0, 0.25, 0.5, 0.75, 1],
  format = (v) => v.toFixed(2),
}: LineChartProps) {
  const px = (i: number) => PAD.left + (i * (W - PAD.left - PAD.right)) / Math.max(1, x.length - 1);
  const py = (v: number) => PAD.top + ((yMax - v) * (H - PAD.top - PAD.bottom)) / (yMax - yMin);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={styles.chart} role="img" aria-label={label}>
      {yTicks.map((t) => (
        <g key={t}>
          <line x1={PAD.left} x2={W - PAD.right} y1={py(t)} y2={py(t)} className={styles.grid} />
          <text x={PAD.left - 6} y={py(t)} className={styles.yTick}>
            {format(t)}
          </text>
        </g>
      ))}
      {x.map((t, i) => (
        <text key={t} x={px(i)} y={H - 10} className={styles.xTick}>
          {t}
        </text>
      ))}
      {series.map((s) => {
        const pts = s.values
          .map((v, i) => (v === null ? null : [px(i), py(v)]))
          .filter((p): p is number[] => p !== null);
        if (!pts.length) return null;
        const last = pts[pts.length - 1];
        const lastValue = [...s.values].reverse().find((v) => v !== null) as number;
        return (
          <g key={s.name}>
            <polyline
              points={pts.map((p) => p.join(",")).join(" ")}
              className={mergeClassProp(
                styles.line,
                s.emphasis && styles.lineEmphasis,
                s.dashed && styles.lineDashed,
              )}
            />
            {pts.map((p) => (
              <circle
                key={p.join(",")}
                cx={p[0]}
                cy={p[1]}
                r={s.emphasis ? 3.5 : 2.5}
                className={mergeClassProp(styles.dot, s.emphasis && styles.dotEmphasis)}
              />
            ))}
            <text
              x={last[0] + 8}
              y={last[1]}
              className={mergeClassProp(styles.endLabel, s.emphasis && styles.endLabelEmphasis)}
            >
              {s.name} {format(lastValue)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
