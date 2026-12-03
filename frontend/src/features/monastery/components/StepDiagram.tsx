import { useId } from "react";

import { wrapLabel } from "../data/map";

import styles from "./StepDiagram.module.scss";

const BOX_W = 150;
const BOX_H = 52;
const GAP = 34;

// "How it works": a node's steps as simple boxes and arrows (our own SVG, left to right).
export function StepDiagram({ steps, label }: { steps: string[]; label: string }) {
  const marker = useId().replace(/:/g, "");
  const width = steps.length * BOX_W + (steps.length - 1) * GAP + 4;
  return (
    <svg
      viewBox={`0 0 ${width} ${BOX_H + 4}`}
      className={styles.diagram}
      role="img"
      aria-label={label}
      style={{ maxWidth: `${width}px` }}
    >
      <defs>
        <marker
          id={marker}
          viewBox="0 0 10 10"
          refX="9"
          refY="5"
          markerUnits="userSpaceOnUse"
          markerWidth="9"
          markerHeight="9"
          orient="auto"
        >
          <path d="M 0 0 L 10 5 L 0 10 z" className={styles.arrowHead} />
        </marker>
      </defs>
      {steps.map((step, i) => {
        const x = 2 + i * (BOX_W + GAP);
        const lines = wrapLabel(step, 18);
        return (
          <g key={step}>
            <rect x={x} y={2} width={BOX_W} height={BOX_H} rx={8} className={styles.box} />
            <text
              x={x + BOX_W / 2}
              y={2 + BOX_H / 2 - (lines.length - 1) * 8}
              className={styles.text}
            >
              {lines.map((line, j) => (
                <tspan key={line} x={x + BOX_W / 2} dy={j === 0 ? 0 : 16}>
                  {line}
                </tspan>
              ))}
            </text>
            {i < steps.length - 1 && (
              <path
                d={`M ${x + BOX_W + 3} ${2 + BOX_H / 2} H ${x + BOX_W + GAP - 3}`}
                className={styles.arrow}
                markerEnd={`url(#${marker})`}
              />
            )}
          </g>
        );
      })}
    </svg>
  );
}
