import { ArrowRight } from "lucide-react";

import { moreViews, nodeResults } from "../data/map";
import type { MapNode, SnapshotV9 } from "../data/types";
import type { View } from "../data/views";
import { mt, type MonasteryKey } from "../strings";
import { MetricBar } from "./MetricBar";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./NodeResults.module.scss";

interface NodeResultsProps {
  node: MapNode;
  snapshot: SnapshotV9;
  onOpenView: (view: View) => void;
  large?: boolean;
  showChart?: boolean;
  /** Below the map: no description (it is in "How it works"); table and chart side by side. */
  wide?: boolean;
}

const key = (k: string) => `map.results.${k}` as MonasteryKey;

// One map node: its description, one table of results, at most one chart, a link to the detail view.
export function NodeResults({
  node,
  snapshot,
  onOpenView,
  large,
  showChart = true,
  wide,
}: NodeResultsProps) {
  const r = nodeResults(node, snapshot);
  return (
    <div
      className={mergeClassProp(
        styles.results,
        large && styles.resultsLarge,
        wide && styles.resultsWide,
      )}
    >
      {!wide && <p className={styles.description}>{node.text}</p>}
      {node.chosen && (
        <p className={styles.chosen}>{mt("map.chosenFor", { system: node.chosen })}</p>
      )}
      {!r && <p className={common.hint}>{mt("map.results.none")}</p>}
      {r?.note && <p className={styles.note}>{mt(key(r.note.key), r.note.values)}</p>}
      <div className={styles.data}>
        {r && r.rows.length > 0 && (
          <div className={styles.tableWrap}>
            <Table className={styles.table}>
              <TableHeader>
                <TableRow>
                  {r.columns.map((c, i) => (
                    <TableHead key={c} className={i > 0 ? styles.numberCell : undefined}>
                      {mt(key(c))}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {r.rows.map((row) => (
                  <TableRow key={row[0]}>
                    {row.map((cell, i) => (
                      <TableCell
                        key={`${row[0]}-${i}`}
                        className={i > 0 ? styles.numberCell : styles.labelCell}
                      >
                        {cell}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        {showChart && r?.chart && (
          <figure className={styles.chart}>
            <figcaption className={styles.chartTitle}>{mt(key(r.chart.title))}</figcaption>
            {r.chart.bars.map((b) => (
              <div key={b.label} className={styles.barRow}>
                <span className={styles.barLabel}>{b.label}</span>
                <MetricBar
                  value={b.value}
                  ci={b.ci}
                  emphasis={b.emphasis}
                  muted={b.muted}
                  label={b.label}
                />
              </div>
            ))}
          </figure>
        )}
      </div>
      {r && (
        <div className={styles.links}>
          {[r.view, ...moreViews(node.id, r.view)].map((v, i) => (
            <Button
              key={v}
              variant={i === 0 ? "outline" : "ghost"}
              size="sm"
              onClick={() => onOpenView(v)}
            >
              {mt("map.open", { view: mt(`views.${v}` as MonasteryKey) })}
              <ArrowRight aria-hidden />
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}
