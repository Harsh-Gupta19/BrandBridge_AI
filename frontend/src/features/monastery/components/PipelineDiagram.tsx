import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import {
  DESIGN_WIDTH,
  edgePath,
  geometry,
  REFERENCE,
  SELECTED,
  STAGES,
  wrapLabel,
  type Box,
} from "../data/map";
import type { MapNode, MapSection } from "../data/types";
import { mt, type MonasteryKey } from "../strings";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./PipelineDiagram.module.scss";

interface PipelineDiagramProps {
  map: MapSection;
  selected: string | null;
  onSelect?: (id: string) => void;
  /** Presentation strip: fits its box, not interactive. */
  compact?: boolean;
  zoom?: number;
  /** Nodes on a highlighted path (a caption's walk); connectors between them are highlighted. */
  path?: string[];
}

const CHAR_PX = 8.2; // average width of a 15 px label character
const TAG_W = 26; // room for the selected-system tag at a dimension's right edge

/** Container width, followed with a ResizeObserver (the design width where none exists). */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(DESIGN_WIDTH);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) =>
      setWidth(Math.round(e.contentRect.width) || DESIGN_WIDTH),
    );
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

// A node's text: its name (15 px, up to two lines), "reference only" under B0 / Z, and the
// selected system (A / C1) as a small tag at a dimension's right edge.
function NodeText({ node, box }: { node: MapNode; box: Box }) {
  const reference = REFERENCE.has(node.id);
  const room = box.w - 14 - (node.chosen ? TAG_W : 0);
  const lines = wrapLabel(node.label, Math.max(8, Math.floor(room / CHAR_PX)));
  const lineH = 17;
  const block = lines.length * lineH + (reference ? 14 : 0);
  const cx = (box.w - (node.chosen ? TAG_W : 0)) / 2;
  const y0 = box.h / 2 - block / 2 + lineH / 2;
  return (
    <>
      <text x={cx} y={y0} className={styles.label}>
        {lines.map((line, i) => (
          <tspan key={line} x={cx} dy={i === 0 ? 0 : lineH}>
            {line}
          </tspan>
        ))}
      </text>
      {reference && (
        <text x={cx} y={y0 + lines.length * lineH - 3} className={styles.subLabel}>
          {mt("map.referenceOnly")}
        </text>
      )}
      {node.chosen && (
        <g transform={`translate(${box.w - TAG_W - 4} ${box.h / 2 - 10})`}>
          <rect width={TAG_W} height={20} rx={6} className={styles.tag} />
          <text x={TAG_W / 2} y={10} className={styles.tagText}>
            {node.chosen}
          </text>
        </g>
      )}
    </>
  );
}

type EdgeState = "plain" | "chosen" | "path" | "active";
const EDGE_ORDER: Record<EdgeState, number> = { plain: 0, chosen: 1, path: 2, active: 3 };

// The pipeline in six labelled stages; the selected systems (A, C1) and their connectors stand out.
export function PipelineDiagram({
  map,
  selected,
  onSelect,
  compact,
  zoom = 1,
  path,
}: PipelineDiagramProps) {
  const [ref, container] = useWidth();
  const markerId = useId().replace(/:/g, "");
  // Laid out at the design width; wider containers scale it up, narrower ones keep the text size
  // and the frame scrolls sideways (re-laying it out narrower ran labels into their badges).
  const g = geometry(DESIGN_WIDTH, map.edges);
  const drawnW = compact ? undefined : Math.max(container, DESIGN_WIDTH) * zoom;
  const onPath = new Set(path ?? []);
  const byId = Object.fromEntries(map.nodes.map((n) => [n.id, n]));
  const press = (id: string) => (e: KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onSelect?.(id);
    }
  };
  const state = (from: string, to: string): EdgeState => {
    if (selected !== null && (from === selected || to === selected)) return "active";
    if (onPath.size) return onPath.has(from) && onPath.has(to) ? "path" : "plain";
    if (SELECTED.has(from) || SELECTED.has(to)) return "chosen";
    return "plain";
  };
  // Highlighted connectors are drawn last, so they sit on top of shared gutter segments.
  const drawn = map.edges
    .filter((e) => g.nodes[e.from] && g.nodes[e.to])
    .map((e) => ({ ...e, state: state(e.from, e.to) }))
    .sort((a, b) => EDGE_ORDER[a.state] - EDGE_ORDER[b.state]);

  return (
    <div ref={ref} className={mergeClassProp(styles.frame, compact && styles.frameCompact)}>
      <svg
        viewBox={`0 0 ${g.width} ${g.height}`}
        width={drawnW}
        className={mergeClassProp(
          styles.diagram,
          compact && styles.diagramCompact,
          onPath.size > 0 && styles.diagramFollowing,
        )}
        role="group"
        aria-label={mt("map.diagram")}
      >
        <defs>
          {(Object.keys(EDGE_ORDER) as EdgeState[]).map((k) => (
            <marker
              key={k}
              id={`${markerId}-${k}`}
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerUnits="userSpaceOnUse"
              markerWidth="9"
              markerHeight="9"
              orient="auto-start-reverse"
            >
              <path d="M 0 0 L 10 5 L 0 10 z" className={styles[`arrow_${k}`]} />
            </marker>
          ))}
        </defs>

        {g.stages.map((st) => (
          <g key={st.key}>
            <rect
              x={st.x}
              y={4}
              width={st.w}
              height={g.height - 8}
              rx={14}
              className={styles.stage}
            />
            <text x={st.x + st.w / 2} y={30} className={styles.stageHeader}>
              {mt(`map.stages.${st.key}` as MonasteryKey)}
            </text>
          </g>
        ))}

        {drawn.map((e) => (
          <path
            key={`${e.from}-${e.to}`}
            d={edgePath(g, e.from, e.to)}
            className={mergeClassProp(styles.edge, styles[`edge_${e.state}`])}
            markerEnd={`url(#${markerId}-${e.state})`}
          />
        ))}

        {STAGES.flatMap((s) => [...s.nodes]).map((id) => {
          const node = byId[id];
          const box = g.nodes[id];
          if (!node || !box) return null;
          const isSelected = id === selected;
          return (
            <g
              key={id}
              transform={`translate(${box.x} ${box.y})`}
              className={mergeClassProp(
                styles.node,
                onSelect && styles.nodeInteractive,
                styles[`node_${node.group}`],
                REFERENCE.has(id) && styles.nodeReference,
                SELECTED.has(id) && styles.nodeChosen,
                onPath.size > 0 && !onPath.has(id) && styles.nodeOffPath,
                onPath.has(id) && styles.nodeOnPath,
                isSelected && styles.nodeSelected,
              )}
              role={onSelect ? "button" : undefined}
              tabIndex={onSelect ? 0 : undefined}
              aria-pressed={onSelect ? isSelected : undefined}
              aria-label={node.label}
              data-node={id}
              onClick={onSelect ? () => onSelect(id) : undefined}
              onKeyDown={onSelect ? press(id) : undefined}
            >
              <rect width={box.w} height={box.h} rx={10} className={styles.box} />
              <NodeText node={node} box={box} />
            </g>
          );
        })}
      </svg>
    </div>
  );
}
