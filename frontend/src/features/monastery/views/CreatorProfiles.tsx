import { useState } from "react";

import { Choice } from "../components/Choice";
import { MetricBar } from "../components/MetricBar";
import { f3 } from "../data/format";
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

type Scope = "public" | "all";

// Creator profiles from post predictions (M1 hard counts): public-majority creators are the
// headline (D156), all validation creators secondary; stability curve; test creators.
export function CreatorProfiles({
  p7,
  testProfile,
}: {
  p7: NonNullable<SnapshotV7["phase7"]>;
  testProfile?: NonNullable<SnapshotV7["phase9"]>["test"]["creator_profiles"];
}) {
  const [scope, setScope] = useState<Scope>("public");
  const stability = p7.C?.stability.M1 ?? {};
  const ns = [...new Set(Object.keys(stability).map((k) => Number(k.split(":")[1])))].sort(
    (a, b) => a - b,
  );
  return (
    <div className={styles.view}>
      <Card>
        <CardHeader>
          <CardTitle>{mt("views.profiles")}</CardTitle>
          {testProfile && (
            <CardDescription>
              {mt("profiles.testCreators", {
                top1: f3(testProfile.top1.value),
                top2: f3(testProfile.top2.value),
                kappa: f3(testProfile.category_fit.kappa),
                creators: testProfile.creators,
              })}
            </CardDescription>
          )}
        </CardHeader>
        <CardContent className={styles.view}>
          <Choice<Scope>
            value={scope}
            label={mt("profiles.scope")}
            onChange={setScope}
            options={[
              { value: "public", label: mt("profiles.publicMajority") },
              { value: "all", label: mt("profiles.all") },
            ]}
          />
          <div className={styles.tableWrap}>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{mt("common.system")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("common.creators")}</TableHead>
                  <TableHead>{mt("profiles.top1")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("profiles.top2")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("profiles.jaccard")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("profiles.shareMae")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("profiles.categoryFit")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("profiles.sponsored")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {Object.entries(p7).map(([sys, v]) => {
                  const m = (scope === "public" ? v.methods_public_majority : v.methods)?.M1;
                  if (!m) return null;
                  return (
                    <TableRow key={sys}>
                      <TableCell className={styles.systemCell}>{sys}</TableCell>
                      <TableCell className={styles.numberCell}>{m.creators}</TableCell>
                      <TableCell>
                        <MetricBar value={m.top1.value} ci={m.top1.ci95} lo={0.8} label={sys} />
                      </TableCell>
                      <TableCell className={styles.numberCell}>{f3(m.top2.value)}</TableCell>
                      <TableCell className={styles.numberCell}>{f3(m.jaccard.value)}</TableCell>
                      <TableCell className={styles.numberCell}>{f3(m.share_mae.value)}</TableCell>
                      <TableCell className={styles.numberCell}>
                        {f3(m.category_fit.kappa)}
                      </TableCell>
                      <TableCell className={styles.numberCell}>
                        {f3(m.sponsored_heavy.kappa)}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
      {ns.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>{mt("profiles.stability")}</CardTitle>
          </CardHeader>
          <CardContent className={styles.view}>
            {(["random", "most_recent"] as const).map((mode) => (
              <div key={mode} className={styles.view}>
                <p className={styles.cardNote}>
                  {mt(mode === "random" ? "profiles.random" : "profiles.recent")}
                </p>
                {ns.map((n) => {
                  const v = stability[`${mode}:${n}`]?.top1;
                  return v === undefined ? null : (
                    <div key={n} className={styles.stabilityRow}>
                      <span className={styles.cardNote}>{mt("profiles.postsUsed", { n })}</span>
                      <MetricBar value={v} lo={0.8} label={`${mode} ${n}`} />
                    </div>
                  );
                })}
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
