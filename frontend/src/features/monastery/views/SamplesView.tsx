import { CheckCircle2, TriangleAlert, XCircle } from "lucide-react";
import { useMemo, useState } from "react";

import { Choice } from "../components/Choice";
import { f3, words } from "../data/format";
import {
  filterSamples,
  fromPack,
  fromSynthetic,
  labelsOf,
  NO_FILTER,
  SAMPLE_DIMS,
  wrongCount,
  type Sample,
  type SampleFilter,
} from "../data/samples";
import type { Example, PrivatePack } from "../data/types";
import { mt } from "../strings";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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

import styles from "./SamplesView.module.scss";

const ALL = "all";

function SampleDetail({ s }: { s: Sample }) {
  const p = s.pack;
  return (
    <div className={styles.detail}>
      <section className={styles.block}>
        <h3 className={styles.blockTitle}>{mt("samples.caption")}</h3>
        <pre className={styles.caption}>{s.caption || mt("samples.empty")}</pre>
      </section>
      {p && (
        <section className={styles.block}>
          <h3 className={styles.blockTitle}>
            {mt("samples.modelInput", { tokens: p.tokens })}
            {p.truncated && ` · ${mt("samples.cut")}`}
          </h3>
          <pre className={styles.mono}>{p.model_input}</pre>
        </section>
      )}
      <section className={styles.block}>
        <h3 className={styles.blockTitle}>{mt("samples.results")}</h3>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{mt("common.dimension")}</TableHead>
              <TableHead>{mt("samples.predicted")}</TableHead>
              <TableHead>{mt("samples.gold")}</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {SAMPLE_DIMS.map((d) => {
              const r = s.results[d];
              return (
                <TableRow key={d}>
                  <TableCell className={styles.dimCell}>{words(d)}</TableCell>
                  {r ? (
                    <>
                      <TableCell className={styles.labelCell}>
                        <span className={styles.system}>{r.system}</span>
                        {r.predicted.length
                          ? r.predicted.map(words).join(", ")
                          : mt("samples.none")}
                        {r.confidence !== undefined && (
                          <span className={styles.conf}> {f3(r.confidence)}</span>
                        )}
                        {r.abstain && (
                          <Badge className={common.badgeWarning}>{mt("samples.abstain")}</Badge>
                        )}
                        {r.decidedBy === "RULE" && (
                          <Badge variant="outline">{mt("samples.rule")}</Badge>
                        )}
                      </TableCell>
                      <TableCell className={styles.labelCell}>
                        {r.gold.length ? r.gold.map(words).join(", ") : mt("samples.none")}
                      </TableCell>
                      <TableCell>
                        {r.right ? (
                          <CheckCircle2
                            className={common.iconSuccess}
                            aria-label={mt("samples.right")}
                          />
                        ) : (
                          <XCircle className={styles.wrongIcon} aria-label={mt("samples.wrong")} />
                        )}
                      </TableCell>
                    </>
                  ) : (
                    <TableCell colSpan={3} className={common.mutedText}>
                      {mt("samples.notScored")}
                    </TableCell>
                  )}
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </section>
    </div>
  );
}

// Sample data: real validation posts (local pack, dev only) or the synthetic examples, with filters.
export function SamplesView({
  examples,
  pack,
  selectedPredictions = false,
}: {
  examples: Example[];
  pack: PrivatePack | null;
  /** v11+: the synthetic examples carry the selected systems' predictions. */
  selectedPredictions?: boolean;
}) {
  const [source, setSource] = useState<"pack" | "synthetic">(pack ? "pack" : "synthetic");
  const [filter, setFilter] = useState<SampleFilter>(NO_FILTER);
  const [current, setCurrent] = useState<string | null>(null);
  const all = useMemo(
    () => (source === "pack" && pack ? fromPack(pack.predictions) : fromSynthetic(examples)),
    [source, pack, examples],
  );
  const shown = useMemo(() => filterSamples(all, filter), [all, filter]);
  const labels = useMemo(
    () => (filter.dimension === ALL ? [] : labelsOf(all, filter.dimension)),
    [all, filter.dimension],
  );
  const selected = shown.find((s) => s.id === current) ?? shown[0];
  const set = (patch: Partial<SampleFilter>) => setFilter((f) => ({ ...f, ...patch }));

  return (
    <div className={styles.root}>
      <div className={styles.banner} role="note">
        <TriangleAlert aria-hidden className={styles.bannerIcon} />
        <p>{source === "pack" ? mt("samples.bannerPack") : mt("samples.bannerSynthetic")}</p>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{mt("samples.title")}</CardTitle>
          <CardDescription>
            {source === "pack"
              ? mt("samples.packHint")
              : pack
                ? mt(
                    selectedPredictions ? "samples.syntheticHintSelected" : "samples.syntheticHint",
                  )
                : mt(selectedPredictions ? "samples.noPackSelected" : "samples.noPack")}
          </CardDescription>
        </CardHeader>
        <CardContent className={styles.filters}>
          {pack && (
            <Choice
              value={source}
              label={mt("samples.source")}
              onChange={(v) => {
                setSource(v);
                setFilter(NO_FILTER);
              }}
              options={[
                { value: "pack", label: mt("samples.sourcePack") },
                { value: "synthetic", label: mt("samples.sourceSynthetic") },
              ]}
            />
          )}
          <Select value={filter.dimension} onValueChange={(v) => set({ dimension: v, label: ALL })}>
            <SelectTrigger className={styles.select} aria-label={mt("common.dimension")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>{mt("samples.anyDimension")}</SelectItem>
              {SAMPLE_DIMS.map((d) => (
                <SelectItem key={d} value={d}>
                  {words(d)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select
            value={filter.label}
            onValueChange={(v) => set({ label: v })}
            disabled={filter.dimension === ALL}
          >
            <SelectTrigger className={styles.select} aria-label={mt("samples.label")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>{mt("samples.anyLabel")}</SelectItem>
              {labels.map((l) => (
                <SelectItem key={l} value={l}>
                  {words(l)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Choice
            value={filter.platform}
            label={mt("samples.platform")}
            onChange={(v) => set({ platform: v })}
            options={[
              { value: ALL, label: mt("samples.allPlatforms") },
              { value: "instagram", label: mt("platform.instagram") },
              { value: "youtube", label: mt("platform.youtube") },
            ]}
          />
          <Choice
            value={filter.outcome}
            label={mt("samples.outcome")}
            onChange={(v) => set({ outcome: v })}
            options={[
              { value: "all", label: mt("samples.all") },
              { value: "right", label: mt("samples.rightOnly") },
              { value: "wrong", label: mt("samples.wrongOnly") },
            ]}
          />
        </CardContent>
      </Card>

      <div className={styles.split}>
        <Card className={styles.listCard}>
          <CardHeader>
            <CardDescription>
              {mt("samples.count", { shown: shown.length, total: all.length })}
            </CardDescription>
          </CardHeader>
          <CardContent className={styles.list}>
            {shown.map((s) => {
              const n = wrongCount(s);
              return (
                <button
                  key={s.id}
                  type="button"
                  aria-pressed={selected?.id === s.id}
                  className={mergeClassProp(
                    styles.item,
                    selected?.id === s.id && styles.itemSelected,
                  )}
                  onClick={() => setCurrent(s.id)}
                >
                  <span className={styles.itemMeta}>
                    <Badge variant="outline">{s.platform}</Badge>
                    <Badge variant="outline">{s.provenance}</Badge>
                    {n > 0 ? (
                      <Badge className={common.badgeDestructive}>
                        {mt("samples.nWrong", { n })}
                      </Badge>
                    ) : (
                      <Badge className={common.badgeSuccess}>{mt("samples.allRight")}</Badge>
                    )}
                  </span>
                  <span className={styles.snippet}>{s.caption || mt("samples.empty")}</span>
                </button>
              );
            })}
            {shown.length === 0 && <p className={common.hint}>{mt("samples.noMatch")}</p>}
          </CardContent>
        </Card>
        <Card>
          <CardContent className={styles.detailWrap}>
            {selected ? (
              <SampleDetail s={selected} />
            ) : (
              <p className={common.hint}>{mt("samples.noMatch")}</p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
