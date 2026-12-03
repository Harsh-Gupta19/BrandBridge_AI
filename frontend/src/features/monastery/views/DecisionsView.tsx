import { useMemo, useState } from "react";

import { Choice } from "../components/Choice";
import { phaseOrder, plainText } from "../data/text";
import type { Decision, Deviation } from "../data/types";
import { mt } from "../strings";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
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

const ALL = "all";

// The decision log (searchable, by phase) and the protocol deviations.
export function DecisionsView({
  decisions,
  deviations,
}: {
  decisions: Decision[];
  deviations: Deviation[];
}) {
  const [query, setQuery] = useState("");
  const [phase, setPhase] = useState(ALL);
  const phases = useMemo(
    () => [...new Set(decisions.map((d) => d.phase))].sort((a, b) => phaseOrder(a) - phaseOrder(b)),
    [decisions],
  );
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return decisions.filter(
      (d) =>
        (phase === ALL || d.phase === phase) &&
        (!q || `${d.id} ${d.decision} ${d.why}`.toLowerCase().includes(q)),
    );
  }, [decisions, phase, query]);
  return (
    <div className={styles.view}>
      <Card>
        <CardHeader>
          <CardTitle>{mt("views.decisions")}</CardTitle>
          <CardDescription>
            {mt("decisions.count", { shown: shown.length, total: decisions.length })}
          </CardDescription>
        </CardHeader>
        <CardContent className={styles.view}>
          <div className={styles.controls}>
            <Input
              className={styles.search}
              value={query}
              placeholder={mt("decisions.search")}
              aria-label={mt("decisions.search")}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Choice
              value={phase}
              label={mt("decisions.allPhases")}
              onChange={setPhase}
              options={[
                { value: ALL, label: mt("decisions.allPhases") },
                ...phases.map((p) => ({ value: p, label: mt("decisions.phase", { phase: p }) })),
              ]}
            />
          </div>
          <div className={styles.tableWrap}>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{mt("decisions.id")}</TableHead>
                  <TableHead>{mt("decisions.phaseColumn")}</TableHead>
                  <TableHead>{mt("views.decisions")}</TableHead>
                  <TableHead>{mt("decisions.why")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((d) => (
                  <TableRow key={d.id}>
                    <TableCell className={styles.idCell}>
                      {d.id}
                      <br />
                      {d.date}
                    </TableCell>
                    <TableCell className={styles.idCell}>{d.phase}</TableCell>
                    <TableCell className={styles.textCell}>{plainText(d.decision)}</TableCell>
                    <TableCell className={mergeClassProp(styles.textCell, styles.cardNote)}>
                      {plainText(d.why)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{mt("decisions.deviations")}</CardTitle>
        </CardHeader>
        <CardContent className={styles.tableWrap}>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{mt("decisions.date")}</TableHead>
                <TableHead>{mt("decisions.change")}</TableHead>
                <TableHead>{mt("decisions.reason")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {deviations.map((d, i) => (
                <TableRow key={`${d.date}-${i}`}>
                  <TableCell className={styles.idCell}>{d.date}</TableCell>
                  <TableCell className={styles.textCell}>{plainText(d.change)}</TableCell>
                  <TableCell className={mergeClassProp(styles.textCell, styles.cardNote)}>
                    {plainText(d.reason)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}
