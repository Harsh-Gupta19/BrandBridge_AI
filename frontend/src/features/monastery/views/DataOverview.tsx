import { useState } from "react";

import { Choice } from "../components/Choice";
import { MetricBar } from "../components/MetricBar";
import { count, words } from "../data/format";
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

import styles from "./views.module.scss";

const SPLITS = ["train", "validation", "test"] as const;

// Database totals and dataset_v1: splits by creator, platform × provenance, label sources, the
// 26 Nov test batch, masks and label counts (aggregates only).
export function DataOverview({ data }: { data: NonNullable<SnapshotV7["data"]> }) {
  const ds = data.dataset_v1;
  const dims = Object.keys(ds.label_counts);
  const [dim, setDim] = useState(dims.includes("category") ? "category" : dims[0]);
  const labels = Object.entries(ds.label_counts[dim] ?? {}).sort(
    (a, b) => (b[1].train ?? 0) - (a[1].train ?? 0),
  );
  const maxTrain = Math.max(1, ...labels.map(([, c]) => c.train ?? 0));
  const tb = ds.test_label_batch_26nov;
  return (
    <div className={styles.view}>
      <div className={styles.cardGrid}>
        <Card>
          <CardHeader>
            <CardTitle>{mt("data.database")}</CardTitle>
            <CardDescription>
              {mt("data.databasePosts", {
                posts: count(data.database.posts),
                creators: count(data.database.profile_creators),
              })}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <p className={styles.cardNote}>
              {Object.entries(data.database.profile_creators_by_split)
                .map(([s, n]) => `${s} ${count(n)}`)
                .join(" · ")}
            </p>
            {data.database.by_platform_provenance === null && (
              <p className={styles.cardNote}>{mt("data.databasePending")}</p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{mt("data.dataset")}</CardTitle>
            <CardDescription>
              {mt("data.datasetSummary", { posts: count(ds.posts), creators: count(ds.creators) })}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <p className={styles.bigNumber}>{count(ds.posts)}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{mt("data.batch")}</CardTitle>
            <CardDescription>
              {mt("data.batchSummary", {
                posts: count(tb.posts),
                youtube: count(tb.by_platform.youtube ?? 0),
                instagram: count(tb.by_platform.instagram ?? 0),
              })}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <p className={styles.cardNote}>
              {mt("data.proseSummary", {
                groups: count(ds.prose.groups),
                repeated: count(ds.prose.repeated_groups),
                val: count(ds.prose.validation_seen_in_train),
                test: count(ds.prose.test_seen_in_train),
              })}
            </p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{mt("data.dataset")}</CardTitle>
        </CardHeader>
        <CardContent className={styles.tableWrap}>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{mt("data.split")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("common.creators")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("data.youtube")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("data.igPublic")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("data.igSynthetic")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("data.aiLabels")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("data.importedLabels")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("common.posts")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {SPLITS.map((s) => {
                const x = ds.splits[s];
                if (!x) return null;
                const bp = x.by_platform_provenance;
                return (
                  <TableRow key={s}>
                    <TableCell>{s}</TableCell>
                    <TableCell className={styles.numberCell}>{count(x.creators)}</TableCell>
                    <TableCell className={styles.numberCell}>
                      {count(bp["youtube public"] ?? 0)}
                    </TableCell>
                    <TableCell className={styles.numberCell}>
                      {count(bp["instagram public"] ?? 0)}
                    </TableCell>
                    <TableCell className={styles.numberCell}>
                      {count(bp["instagram synthetic"] ?? 0)}
                    </TableCell>
                    <TableCell className={styles.numberCell}>
                      {count(x.label_source.ai ?? 0)}
                    </TableCell>
                    <TableCell className={styles.numberCell}>
                      {count(x.label_source.imported ?? 0)}
                    </TableCell>
                    <TableCell className={styles.numberCell}>{count(x.posts)}</TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{mt("data.masks")}</CardTitle>
          <CardDescription>{mt("data.masksHint")}</CardDescription>
        </CardHeader>
        <CardContent className={styles.tableWrap}>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{mt("common.dimension")}</TableHead>
                <TableHead className={styles.numberCell}>{mt("common.posts")}</TableHead>
                <TableHead>{mt("data.reasons")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {Object.entries(ds.mask_reasons).map(([d, reasons]) => (
                <TableRow key={d}>
                  <TableCell>{words(d)}</TableCell>
                  <TableCell className={styles.numberCell}>
                    {count(Object.values(reasons).reduce((a, b) => a + b, 0))}
                  </TableCell>
                  <TableCell className={styles.textCell}>
                    {Object.entries(reasons)
                      .map(([r, n]) => `${words(r)} ${count(n)}`)
                      .join(" · ") || "—"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{mt("data.labels")}</CardTitle>
        </CardHeader>
        <CardContent className={styles.view}>
          <Choice
            value={dim}
            label={mt("common.dimension")}
            options={dims.map((d) => ({ value: d, label: words(d) }))}
            onChange={setDim}
          />
          <div className={styles.tableWrap}>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{mt("data.label")}</TableHead>
                  {SPLITS.map((s) => (
                    <TableHead key={s} className={styles.numberCell}>
                      {s}
                    </TableHead>
                  ))}
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {labels.map(([label, c]) => (
                  <TableRow key={label}>
                    <TableCell className={styles.systemCell}>{words(label)}</TableCell>
                    {SPLITS.map((s) => (
                      <TableCell key={s} className={styles.numberCell}>
                        {count(c[s] ?? 0)}
                      </TableCell>
                    ))}
                    <TableCell>
                      <MetricBar
                        value={(c.train ?? 0) / maxTrain}
                        muted
                        hideValue
                        label={words(label)}
                      />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
