import { ChevronDown, ChevronRight } from "lucide-react";
import { useMemo, useState } from "react";

import { Choice } from "../components/Choice";
import { MetricBar } from "../components/MetricBar";
import { count, words } from "../data/format";
import {
  categoryTree,
  FILTERS,
  findLabel,
  LIST_DIMENSIONS,
  labelKey,
  matches,
  supportOf,
  type Support,
  type TaxonomyFilter,
} from "../data/taxonomy";
import type { TaxonomyLabel, TaxonomySection } from "../data/types";
import { mt, type MonasteryKey } from "../strings";
import { Badge } from "@/components/ui/badge";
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
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./TaxonomyView.module.scss";

const SUPPORT_CLASS: Record<Support, string | undefined> = {
  measurable: common.badgeSuccess,
  lowSupport: common.badgeWarning,
  notTrainable: common.badgeDestructive,
  gate: undefined,
};

function SupportBadge({ label }: { label: TaxonomyLabel }) {
  const s = supportOf(label);
  return (
    <Badge variant={s === "gate" ? "secondary" : "outline"} className={SUPPORT_CLASS[s]}>
      {mt(`taxonomy.${s === "gate" ? "gate" : s}` as MonasteryKey)}
    </Badge>
  );
}

interface LabelButtonProps {
  label: TaxonomyLabel;
  selected: boolean;
  onSelect: (key: string) => void;
}

function LabelButton({ label, selected, onSelect }: LabelButtonProps) {
  const low = supportOf(label) !== "measurable";
  return (
    <button
      type="button"
      className={mergeClassProp(
        styles.label,
        low && styles.labelLow,
        selected && styles.labelSelected,
      )}
      aria-pressed={selected}
      onClick={() => onSelect(labelKey(label))}
    >
      {label.name}
    </button>
  );
}

// The taxonomy: category → subcategory tree and the flat lists, with a label detail panel.
export function TaxonomyView({ taxonomy }: { taxonomy: TaxonomySection }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<TaxonomyFilter>("all");
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string | null>(null);

  const tree = useMemo(() => categoryTree(taxonomy, query), [taxonomy, query]);
  const total = Object.values(taxonomy.dimensions).reduce((n, d) => n + d.labels.length, 0);
  const label = selected ? findLabel(taxonomy, selected) : undefined;
  const searching = query.trim().length > 0;
  const showTree = filter === "all" || filter === "tree";
  const lists = LIST_DIMENSIONS.filter((d) => filter === "all" || filter === d).map(
    (dim) =>
      [dim, (taxonomy.dimensions[dim]?.labels ?? []).filter((l) => matches(l, query))] as const,
  );
  const shown =
    (showTree ? tree.reduce((n, b) => n + 1 + b.children.length, 0) : 0) +
    lists.reduce((n, [, labels]) => n + labels.length, 0);

  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const filterLabel = (f: TaxonomyFilter) =>
    f === "all" ? mt("taxonomy.all") : f === "tree" ? mt("taxonomy.tree") : words(f);

  return (
    <div className={styles.root}>
      <div className={styles.main}>
        <Card>
          <CardHeader>
            <CardTitle>{mt("taxonomy.title")}</CardTitle>
            <CardDescription>{mt("taxonomy.hint", { labels: total })}</CardDescription>
          </CardHeader>
          <CardContent className={styles.controls}>
            <Input
              className={styles.search}
              value={query}
              placeholder={mt("taxonomy.search")}
              aria-label={mt("taxonomy.search")}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Choice
              value={filter}
              label={mt("common.dimension")}
              onChange={setFilter}
              options={FILTERS.map((f) => ({ value: f, label: filterLabel(f) }))}
            />
          </CardContent>
        </Card>

        {showTree && tree.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle>{mt("taxonomy.tree")}</CardTitle>
            </CardHeader>
            <CardContent>
              <ul className={styles.tree}>
                {tree.map((b) => {
                  const isOpen = searching || open.has(b.category.id);
                  const name = b.category.name;
                  return (
                    <li key={b.category.id} className={styles.branch}>
                      <div className={styles.branchRow}>
                        {b.total > 0 ? (
                          <button
                            type="button"
                            className={styles.expand}
                            aria-expanded={isOpen}
                            aria-label={mt(isOpen ? "taxonomy.collapse" : "taxonomy.expand", {
                              name,
                            })}
                            onClick={() => toggle(b.category.id)}
                            disabled={searching}
                          >
                            {isOpen ? (
                              <ChevronDown className={common.iconSmall} aria-hidden />
                            ) : (
                              <ChevronRight className={common.iconSmall} aria-hidden />
                            )}
                          </button>
                        ) : (
                          <span className={styles.expandSpacer} />
                        )}
                        <LabelButton
                          label={b.category}
                          selected={selected === labelKey(b.category)}
                          onSelect={setSelected}
                        />
                        {b.total > 0 && (
                          <span className={styles.childCount}>
                            {mt("taxonomy.subcategories", { n: b.total })}
                          </span>
                        )}
                      </div>
                      {isOpen && b.children.length > 0 && (
                        <ul className={styles.children}>
                          {b.children.map((c) => (
                            <li key={c.id}>
                              <LabelButton
                                label={c}
                                selected={selected === labelKey(c)}
                                onSelect={setSelected}
                              />
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  );
                })}
              </ul>
            </CardContent>
          </Card>
        )}

        {lists.map(([dim, labels]) => {
          if (labels.length === 0) return null;
          return (
            <Card key={dim}>
              <CardHeader>
                <CardTitle>{words(dim)}</CardTitle>
              </CardHeader>
              <CardContent className={styles.list}>
                {labels.map((l) => (
                  <LabelButton
                    key={l.id}
                    label={l}
                    selected={selected === labelKey(l)}
                    onSelect={setSelected}
                  />
                ))}
              </CardContent>
            </Card>
          );
        })}
        {shown === 0 && <p className={common.hint}>{mt("taxonomy.noMatch")}</p>}
      </div>

      <Card className={styles.panel} aria-live="polite">
        {label ? (
          <LabelDetail label={label} taxonomy={taxonomy} />
        ) : (
          <CardContent>
            <p className={common.hint}>{mt("taxonomy.selectHint")}</p>
          </CardContent>
        )}
      </Card>
    </div>
  );
}

function LabelDetail({ label, taxonomy }: { label: TaxonomyLabel; taxonomy: TaxonomySection }) {
  const system = taxonomy.dimensions[label.dimension]?.chosen_system ?? "";
  const splits = [
    ["train", label.train],
    ["validation", label.validation],
    ["test", label.test],
  ] as const;
  return (
    <>
      <CardHeader>
        <CardTitle>{label.name}</CardTitle>
        <CardDescription className={styles.labelMeta}>
          <span className={styles.labelId}>{label.id}</span>
          <span>{words(label.dimension)}</span>
          {label.parent_name && <span>{mt("taxonomy.parent", { name: label.parent_name })}</span>}
        </CardDescription>
        <div className={common.rowWrap}>
          <SupportBadge label={label} />
        </div>
      </CardHeader>
      <CardContent className={styles.detail}>
        <section className={styles.detailSection}>
          <h3 className={styles.detailHeading}>{mt("taxonomy.definition")}</h3>
          <p className={styles.definition}>{label.definition}</p>
          {label.definition_status.startsWith("draft") && (
            <p className={common.hint}>{mt("taxonomy.draft")}</p>
          )}
          {label.note && <p className={common.hint}>{label.note}</p>}
        </section>
        <section className={styles.detailSection}>
          <h3 className={styles.detailHeading}>{mt("taxonomy.cues")}</h3>
          {label.cues.length > 0 ? (
            <div className={styles.cues}>
              {label.cues.map((c) => (
                <span key={c} className={styles.cue}>
                  {c}
                </span>
              ))}
            </div>
          ) : (
            <p className={common.hint}>{mt("taxonomy.noCues")}</p>
          )}
          <p className={common.hint}>{mt("taxonomy.cueSource", { source: label.cue_source })}</p>
        </section>
        {label.head_class && (
          <section className={styles.detailSection}>
            <h3 className={styles.detailHeading}>{mt("taxonomy.counts")}</h3>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{mt("taxonomy.split")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("common.posts")}</TableHead>
                  <TableHead className={styles.numberCell}>{mt("common.creators")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {splits.map(([sp, c]) => (
                  <TableRow key={sp}>
                    <TableCell>{mt(`taxonomy.${sp}` as MonasteryKey)}</TableCell>
                    <TableCell className={styles.numberCell}>{c ? count(c.posts) : "—"}</TableCell>
                    <TableCell className={styles.numberCell}>
                      {c ? count(c.creators) : "—"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </section>
        )}
        {label.head_class && (
          <section className={styles.detailSection}>
            <h3 className={styles.detailHeading}>{mt("taxonomy.f1", { system })}</h3>
            {label.f1_validation !== null ? (
              <MetricBar
                value={label.f1_validation}
                muted={!label.measurable}
                label={mt("taxonomy.f1", { system })}
              />
            ) : (
              <p className={common.hint}>{mt("taxonomy.f1Missing")}</p>
            )}
            <p className={common.hint}>{mt("taxonomy.f1Test")}</p>
          </section>
        )}
      </CardContent>
    </>
  );
}
