import { CheckCircle2, XCircle } from "lucide-react";

import { words } from "../data/format";
import type { Example } from "../data/types";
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
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./views.module.scss";

// Synthetic validation posts (D105) with their labels and the systems' predictions.
export function ExamplesView({ examples }: { examples: Example[] }) {
  return (
    <div className={styles.view}>
      <p className={styles.cardNote}>{mt("examples.hint")}</p>
      <div className={styles.cardPair}>
        {examples.map((ex) => (
          <Card key={ex.ref}>
            <CardHeader>
              <CardTitle>
                {ex.ref} <Badge variant="outline">{words(ex.platform.toLowerCase())}</Badge>{" "}
                <Badge variant="outline">{words(ex.provenance.toLowerCase())}</Badge>
              </CardTitle>
              <CardDescription className={styles.exampleText}>{ex.text}</CardDescription>
            </CardHeader>
            <CardContent className={styles.tableWrap}>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{mt("common.dimension")}</TableHead>
                    <TableHead>{mt("examples.gold")}</TableHead>
                    <TableHead>{mt("examples.predicted")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {Object.entries(ex.gold).map(([dim, gold]) => {
                    const p = ex.predicted[dim];
                    const ok = p?.label === gold;
                    const Icon = ok ? CheckCircle2 : XCircle;
                    return (
                      <TableRow key={dim}>
                        <TableCell>{words(dim)}</TableCell>
                        <TableCell className={styles.labelCell}>{words(gold)}</TableCell>
                        <TableCell
                          className={mergeClassProp(
                            styles.labelCell,
                            ok ? styles.labelMatch : styles.labelMismatch,
                          )}
                        >
                          <Icon
                            className={mergeClassProp(common.iconSmall)}
                            aria-label={mt(ok ? "examples.match" : "examples.mismatch")}
                          />{" "}
                          {p ? `${words(p.label)} (${p.system})` : "—"}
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
