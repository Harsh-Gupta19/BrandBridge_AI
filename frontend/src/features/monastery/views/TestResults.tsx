import { useState } from "react";

import { Choice } from "../components/Choice";
import { MetricBar } from "../components/MetricBar";
import { f3, interval, percent, signed, words } from "../data/format";
import { sliceRows } from "../data/slices";
import type { SnapshotV7 } from "../data/types";
import { mt } from "../strings";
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

// One-time test: chosen systems vs production today, A vs C1 by slice, abstain, seeds.
export function TestResults({
  boards,
  p9,
}: {
  boards: NonNullable<SnapshotV7["leaderboards"]>;
  p9: NonNullable<SnapshotV7["phase9"]>;
}) {
  const diagDims = Object.keys(p9.diagnostics);
  const [diagDim, setDiagDim] = useState(diagDims[0]);
  const [split, setSplit] = useState("test");
  const validation = boards.final_validation;
  const un = p9.category_unclear_abstain;
  const g = p9.test.gate_unclear;
  return (
    <div className={styles.view}>
      <Card>
        <CardHeader>
          <CardTitle>{mt("test.headline")}</CardTitle>
          <CardDescription>{mt("test.headlineHint")}</CardDescription>
        </CardHeader>
        <CardContent className={styles.tableWrap}>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{mt("common.dimension")}</TableHead>
                <TableHead>{mt("common.system")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("test.validation")}</TableHead>
                <TableHead>{mt("test.test")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("platform.instagram")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("platform.youtube")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("test.realInstagram")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("test.production")}</TableHead>
                <TableHead>{mt("test.delta")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {Object.entries(boards.test).map(([dim, board]) => {
                const ch = board.systems.find((r) => r.chosen);
                const prod = board.systems.find((r) => r.system === "production today");
                const val = validation[dim]?.systems.find((r) => r.system === ch?.system);
                const d = p9.test.chosen_minus_production[dim]?.pooled;
                if (!ch) return null;
                return (
                  <TableRow key={dim}>
                    <TableCell>{words(dim)}</TableCell>
                    <TableCell className={mergeClassProp(styles.systemCell, styles.systemChosen)}>
                      {ch.system}
                    </TableCell>
                    <TableCell className={styles.numberCell}>{f3(val?.pooled.value)}</TableCell>
                    <TableCell>
                      <MetricBar value={ch.pooled.value} ci={ch.pooled.ci95} emphasis label={dim} />
                    </TableCell>
                    <TableCell className={styles.numberCell}>{f3(ch.instagram?.value)}</TableCell>
                    <TableCell className={styles.numberCell}>{f3(ch.youtube?.value)}</TableCell>
                    <TableCell className={styles.numberCell}>
                      {f3(ch.real_instagram?.value)}
                    </TableCell>
                    <TableCell className={styles.numberCell}>{f3(prod?.pooled.value)}</TableCell>
                    <TableCell
                      className={mergeClassProp(
                        styles.numberCell,
                        d?.significant && styles.diffSignificant,
                      )}
                    >
                      {d
                        ? `${signed(d.diff)}${d.significant ? "†" : ""} ${interval(d.ci95, true)}`
                        : "—"}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
          <p className={styles.cardNote}>{mt("common.significant")}</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{mt("test.diagnostics")}</CardTitle>
        </CardHeader>
        <CardContent className={styles.view}>
          <div className={styles.controls}>
            <Choice
              value={diagDim}
              label={mt("common.dimension")}
              onChange={setDiagDim}
              options={diagDims.map((d) => ({ value: d, label: words(d) }))}
            />
            <Choice
              value={split}
              label={mt("test.slice")}
              onChange={setSplit}
              options={[
                { value: "validation", label: mt("test.validation") },
                { value: "test", label: mt("leaderboards.test") },
              ]}
            />
          </div>
          <div className={styles.tableWrap}>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{mt("test.slice")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("common.posts")}</TableHead>
                  <TableHead className={styles.numberCell}>A</TableHead>
                  <TableHead className={styles.numberCell}>C1</TableHead>
                  <TableHead className={styles.numberCell}>C1 − A</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {sliceRows(p9.diagnostics[diagDim]?.[split] ?? { all: { posts: 0 } }).map(
                  ({ label, row }) =>
                    row.A === undefined ? null : (
                      <TableRow key={label}>
                        <TableCell>{label}</TableCell>
                        <TableCell className={styles.numberCell}>
                          {row.posts.toLocaleString("en-US")}
                        </TableCell>
                        <TableCell className={styles.numberCell}>{f3(row.A)}</TableCell>
                        <TableCell className={styles.numberCell}>{f3(row.C1)}</TableCell>
                        <TableCell
                          className={mergeClassProp(
                            styles.numberCell,
                            row.significant && styles.diffSignificant,
                          )}
                        >
                          {`${signed(row.C1_minus_A ?? 0)}${row.significant ? "†" : ""} ${interval(row.C1_minus_A_ci95, true)}`}
                        </TableCell>
                      </TableRow>
                    ),
                )}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>

      <div className={styles.cardPair}>
        <Card>
          <CardHeader>
            <CardTitle>{mt("test.abstain")}</CardTitle>
          </CardHeader>
          <CardContent className={styles.tableWrap}>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{mt("common.dimension")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("test.coverage")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("test.errorAll")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("test.errorKept")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {Object.entries(p9.test.abstain).map(([dim, a]) => (
                  <TableRow key={dim}>
                    <TableCell>{words(dim)}</TableCell>
                    <TableCell className={styles.numberCell}>{f3(a.coverage)}</TableCell>
                    <TableCell className={styles.numberCell}>{f3(a.error_all)}</TableCell>
                    <TableCell className={styles.numberCell}>{f3(a.error_covered)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {un && (
              <p className={styles.cardNote}>
                {mt("test.unclear", {
                  abstain: un.abstain,
                  posts: un.posts,
                  rate: percent(un.abstain_rate),
                  caught: g.true_positives,
                })}
              </p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{mt("test.seeds")}</CardTitle>
          </CardHeader>
          <CardContent className={styles.tableWrap}>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{mt("common.dimension")}</TableHead>
                  <TableHead className={styles.numberCell}>13</TableHead>
                  <TableHead className={styles.numberCell}>14</TableHead>
                  <TableHead className={styles.numberCell}>15</TableHead>
                  <TableHead className={styles.numberCell}>{mt("test.seedMean")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {Object.entries(p9.test.dimensions).map(([dim, x]) =>
                  x.c1_seeds ? (
                    <TableRow key={dim}>
                      <TableCell>{words(dim)}</TableCell>
                      {["13", "14", "15"].map((s) => (
                        <TableCell key={s} className={styles.numberCell}>
                          {f3(x.c1_seeds?.per_seed[s])}
                        </TableCell>
                      ))}
                      <TableCell
                        className={styles.numberCell}
                      >{`${f3(x.c1_seeds.mean)} ± ${f3(x.c1_seeds.sd)}`}</TableCell>
                    </TableRow>
                  ) : null,
                )}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
