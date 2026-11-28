import { useState } from "react";

import { Choice } from "../components/Choice";
import { MetricBar } from "../components/MetricBar";
import { interval, words } from "../data/format";
import { isReference, rowsFor } from "../data/leaderboard";
import type { Platform, SnapshotV7 } from "../data/types";
import { mt } from "../strings";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./views.module.scss";

type Stage = "phase3" | "final" | "test";

// Leaderboards per dimension at three stages, with a combined / Instagram / YouTube toggle.
export function Leaderboards({
  boards,
  chosen,
}: {
  boards: NonNullable<SnapshotV7["leaderboards"]>;
  chosen: Record<string, string>;
}) {
  const [stage, setStage] = useState<Stage>("final");
  const [platform, setPlatform] = useState<Platform>("pooled");
  const source =
    stage === "phase3"
      ? boards.phase3_validation
      : stage === "final"
        ? boards.final_validation
        : boards.test;
  return (
    <div className={styles.view}>
      <div className={styles.controls}>
        <Choice<Stage>
          value={stage}
          label={mt("leaderboards.stage")}
          onChange={setStage}
          options={[
            { value: "phase3", label: mt("leaderboards.phase3") },
            { value: "final", label: mt("leaderboards.final") },
            { value: "test", label: mt("leaderboards.test") },
          ]}
        />
        <Choice<Platform>
          value={platform}
          label={mt("platform.pooled")}
          onChange={setPlatform}
          options={(["pooled", "instagram", "youtube"] as const).map((p) => ({
            value: p,
            label: mt(`platform.${p}`),
          }))}
        />
      </div>
      {stage === "final" && platform !== "pooled" && (
        <p className={styles.cardNote}>{mt("common.noCi")}</p>
      )}
      <div className={styles.cardGrid}>
        {Object.entries(source).map(([dim, board]) => (
          <Card key={dim}>
            <CardHeader>
              <CardTitle>{words(dim)}</CardTitle>
              <CardDescription>
                {mt("leaderboards.metric", { metric: words(board.metric ?? board.primary ?? "") })}
              </CardDescription>
            </CardHeader>
            <CardContent className={styles.tableWrap}>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{mt("common.system")}</TableHead>
                    <TableHead>{mt("common.value")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rowsFor(board, platform).map(({ row, metric }) => {
                    const isChosen =
                      row.chosen ?? (stage !== "phase3" && chosen[dim] === row.system);
                    const ref = isReference(row);
                    return (
                      <TableRow key={row.system}>
                        <TableCell
                          className={mergeClassProp(
                            styles.systemCell,
                            isChosen && styles.systemChosen,
                            ref && styles.systemReference,
                          )}
                          title={interval(metric.ci95)}
                        >
                          {row.system}
                          {isChosen && <Badge className={styles.tag}>{mt("common.chosen")}</Badge>}
                        </TableCell>
                        <TableCell>
                          <MetricBar
                            value={metric.value}
                            ci={metric.ci95}
                            emphasis={isChosen}
                            muted={ref}
                            label={row.system}
                          />
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
