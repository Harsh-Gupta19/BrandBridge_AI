import { f3, words } from "../data/format";
import type { FinalLabel, SingleDecision, Top3, TraceStep, VsThreshold } from "../data/types";
import { mt } from "../strings";
import { MetricBar } from "./MetricBar";
import { Badge } from "@/components/ui/badge";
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

import styles from "./TraceStepView.module.scss";

type Any = Record<string, unknown>;

const DIMS = [
  "category",
  "subcategory",
  "subject_tags",
  "editorial_format",
  "intent",
  "commercial_intent",
  "language",
];

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className={styles.section}>
      <h4 className={styles.sectionTitle}>{title}</h4>
      {children}
    </section>
  );
}

function Chips({ items, kind }: { items: string[]; kind?: string }) {
  if (!items.length) return <span className={common.mutedText}>{mt("trace.none")}</span>;
  return (
    <div className={styles.chips}>
      {items.map((t) => (
        <span key={t} className={mergeClassProp(styles.chip, kind && styles[`chip_${kind}`])}>
          {t}
        </span>
      ))}
    </div>
  );
}

function TopThree({ top }: { top: Top3 }) {
  return (
    <div className={styles.bars}>
      {top.map(([label, p], i) => (
        <div key={label} className={styles.barRow}>
          <span className={mergeClassProp(styles.barLabel, i === 0 && styles.barLabelTop)}>
            {words(label)}
          </span>
          <MetricBar value={p} emphasis={i === 0} label={words(label)} />
        </div>
      ))}
    </div>
  );
}

function Thresholds({ rows }: { rows: VsThreshold[] }) {
  return (
    <Table className={styles.table}>
      <TableHeader>
        <TableRow>
          <TableHead>{mt("trace.label")}</TableHead>
          <TableHead className={styles.num}>{mt("trace.score")}</TableHead>
          <TableHead className={styles.num}>{mt("trace.threshold")}</TableHead>
          <TableHead>{mt("trace.kept")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r) => (
          <TableRow key={r.label}>
            <TableCell className={styles.labelCell}>{words(r.label)}</TableCell>
            <TableCell className={styles.num}>{f3(r.score)}</TableCell>
            <TableCell className={styles.num}>{f3(r.threshold)}</TableCell>
            <TableCell>
              {r.kept ? (
                <Badge className={common.badgeSuccess}>{mt("trace.yes")}</Badge>
              ) : (
                <span className={common.mutedText}>{mt("trace.no")}</span>
              )}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function FinalBadge({ f }: { f: FinalLabel }) {
  const label = f.label ? words(f.label) : (f.labels ?? []).map(words).join(", ") || "—";
  return (
    <div className={styles.final}>
      <span className={styles.finalLabel}>{label}</span>
      {f.confidence !== undefined && (
        <span className={styles.finalMeta}>
          {mt("trace.confidence", { value: f3(f.confidence) })}
        </span>
      )}
      {f.abstain && <Badge className={common.badgeWarning}>{mt("trace.abstain")}</Badge>}
      <Badge variant="outline">{mt("trace.decidedBy", { by: f.decided_by })}</Badge>
      <Badge variant="secondary">{f.component}</Badge>
    </div>
  );
}

function Decide({ d }: { d: SingleDecision }) {
  return (
    <p className={styles.line}>
      {d.rule_fired
        ? mt("trace.ruleFired", { rule: d.rule_fired, label: words(d.rule_label ?? "") })
        : mt("trace.noRule")}{" "}
      {mt("trace.calibration", {
        t: f3(d.temperature),
        raw: f3(d.after_rules_confidence),
        cal: f3(d.calibrated_confidence),
        tau: f3(d.tau),
      })}{" "}
      {d.abstain ? mt("trace.abstains") : mt("trace.keeps")}
    </p>
  );
}

// One node's output for the example caption ("Follow one caption", D192).
export function TraceStepView({ step, large }: { step: TraceStep; large?: boolean }) {
  const s = step as Any;
  const root = mergeClassProp(styles.root, large && styles.rootLarge);
  switch (step.node) {
    case "caption":
      return (
        <div className={root}>
          <Section title={mt("trace.rawCaption", { platform: String(s.platform) })}>
            <pre className={styles.text}>{String(s.text)}</pre>
          </Section>
        </div>
      );
    case "preprocess_v2": {
      const tags = s.hashtags as Record<string, string[]>;
      const links = s.links as { type: string; domain: string; affiliate: boolean }[];
      const removed = s.removed_lines as { rule: string; text: string }[];
      const cut = s.cut as { dropped: string } | null;
      return (
        <div className={mergeClassProp(root, styles.grid)}>
          <Section title={mt("trace.removed", { n: removed.length })}>
            {removed.map((r) => (
              <div key={r.text} className={styles.removed}>
                <span className={styles.struck}>{r.text}</span>
                <Badge variant="outline">{words(r.rule)}</Badge>
              </div>
            ))}
          </Section>
          <Section title={mt("trace.links")}>
            {links.length ? (
              links.map((l) => (
                <p key={l.domain} className={styles.line}>
                  {mt("trace.link", { domain: l.domain, type: words(l.type) })}
                  {l.affiliate && ` · ${mt("trace.affiliate")}`}
                </p>
              ))
            ) : (
              <span className={common.mutedText}>{mt("trace.none")}</span>
            )}
            <p className={common.hint}>{mt("trace.bareLinks")}</p>
          </Section>
          <Section title={mt("trace.hashtags")}>
            <p className={styles.small}>{mt("trace.content")}</p>
            <Chips items={tags.content_segmented} kind="content" />
            <p className={styles.small}>{mt("trace.generic")}</p>
            <Chips items={tags.generic} kind="generic" />
            <p className={styles.small}>{mt("trace.disclosure")}</p>
            <Chips items={tags.disclosure} kind="disclosure" />
          </Section>
          <Section title={mt("trace.masks")}>
            <p className={styles.line}>{mt("trace.handles", { n: Number(s.handles_masked) })}</p>
            <p className={styles.small}>{mt("trace.tagsSection")}</p>
            <Chips items={s.tags_section as string[]} />
            <p className={styles.small}>{mt("trace.linksSection")}</p>
            <Chips items={s.links_section as string[]} />
          </Section>
          <Section
            title={mt("trace.input", { tokens: Number(s.tokens), max: Number(s.max_tokens) })}
          >
            <pre className={styles.mono}>{String(s.model_input)}</pre>
            <p className={common.hint}>
              {cut
                ? mt("trace.cut", { dropped: cut.dropped })
                : s.truncated
                  ? mt("trace.truncated")
                  : mt("trace.notCut")}
            </p>
          </Section>
          <Section title={mt("trace.languageInput")}>
            <pre className={styles.mono}>{String(s.language_input)}</pre>
          </Section>
        </div>
      );
    }
    case "A":
    case "C1": {
      const dims = s.dimensions as Record<
        string,
        { top3_raw?: Top3; vs_threshold?: VsThreshold[] }
      >;
      return (
        <div className={mergeClassProp(root, styles.grid)}>
          {DIMS.filter((d) => dims[d]).map((d) => (
            <Section key={d} title={words(d)}>
              {dims[d].top3_raw ? (
                <TopThree top={dims[d].top3_raw!} />
              ) : (
                <Thresholds rows={dims[d].vs_threshold!} />
              )}
            </Section>
          ))}
        </div>
      );
    }
    case "rules": {
      const dims = s.dimensions as Record<
        string,
        {
          rule_fired: string | null;
          rule_label: string | null;
          model_label: string;
          overrides_model: boolean;
        }
      >;
      return (
        <div className={root}>
          {Object.entries(dims).map(([d, r]) => (
            <Section key={d} title={words(d)}>
              <p className={styles.line}>
                {r.rule_fired
                  ? mt(r.overrides_model ? "trace.ruleOverrides" : "trace.ruleAgrees", {
                      rule: r.rule_fired,
                      label: words(r.rule_label ?? ""),
                      model: words(r.model_label),
                    })
                  : mt("trace.ruleNone", { model: words(r.model_label) })}
              </p>
            </Section>
          ))}
        </div>
      );
    }
    case "calibration": {
      const single = s.single as Record<string, SingleDecision>;
      return (
        <div className={root}>
          <Table className={styles.table}>
            <TableHeader>
              <TableRow>
                <TableHead>{mt("common.dimension")}</TableHead>
                <TableHead className={styles.num}>{mt("trace.t")}</TableHead>
                <TableHead className={styles.num}>{mt("trace.raw")}</TableHead>
                <TableHead className={styles.num}>{mt("trace.calibrated")}</TableHead>
                <TableHead className={styles.num}>{mt("trace.tau")}</TableHead>
                <TableHead>{mt("trace.result")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {Object.entries(single).map(([d, c]) => (
                <TableRow key={d}>
                  <TableCell>{words(d)}</TableCell>
                  <TableCell className={styles.num}>{f3(c.temperature)}</TableCell>
                  <TableCell className={styles.num}>{f3(c.after_rules_confidence)}</TableCell>
                  <TableCell className={styles.num}>{f3(c.calibrated_confidence)}</TableCell>
                  <TableCell className={styles.num}>{f3(c.tau)}</TableCell>
                  <TableCell>{c.abstain ? mt("trace.abstain") : mt("trace.kept")}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <p className={common.hint}>{mt("trace.multiRule")}</p>
        </div>
      );
    }
    case "creator_profile":
      return (
        <div className={root}>
          <p className={styles.line}>{String(s.sentence)}</p>
        </div>
      );
    case "matching":
      return (
        <div className={root}>
          <p className={styles.line}>{mt("map.results.notEvaluated")}</p>
        </div>
      );
    default: {
      const f = s.final as FinalLabel;
      return (
        <div className={root}>
          <Section title={mt("trace.finalLabel")}>
            <FinalBadge f={f} />
          </Section>
          {s.top3_raw ? (
            <Section title={mt("trace.top3", { component: f.component })}>
              <TopThree top={s.top3_raw as Top3} />
            </Section>
          ) : null}
          {s.vs_threshold ? (
            <Section title={mt("trace.vsThreshold")}>
              <Thresholds rows={s.vs_threshold as VsThreshold[]} />
            </Section>
          ) : null}
          {s.decide ? <Decide d={s.decide as SingleDecision} /> : null}
          {s.s2 ? <p className={common.hint}>{String(s.s2)}</p> : null}
        </div>
      );
    }
  }
}
