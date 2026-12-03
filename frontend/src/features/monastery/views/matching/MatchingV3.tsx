import {
  ArrowRight,
  Ban,
  MessageSquareWarning,
  PackageX,
  Scale,
  ScanSearch,
  Shuffle,
  TrendingUp,
  UserX,
} from "lucide-react";
import type { ReactNode } from "react";

import { GainChart } from "../../components/GainChart";
import { MetricBar } from "../../components/MetricBar";
import { StepDiagram } from "../../components/StepDiagram";
import { count, f3, interval, percent, signed } from "../../data/format";
import { loadMatchingV3 } from "../../data/matchingSnapshots";
import type { Estimate, MatchingSnapshotV3, V3Question } from "../../data/matchingTypes";
import {
  MAIN_ARMS,
  QUESTIONS,
  cf2Replication,
  dropOne,
  hyNp,
  kappas,
  testGain,
  validationGain,
} from "../../data/matchingV3";
import { routeHash, type MatchingStep } from "../../data/routes";
import { mt, type MonasteryKey } from "../../strings";
import { MatchingExperiment } from "./MatchingExperiment";

import styles from "./StepContent.module.scss";

/** Matching v3: content-first ranking with derived requirements (final_report.md, snapshot v3). */
export function MatchingV3({ step }: { step: MatchingStep }) {
  return (
    <MatchingExperiment id="matching-v3" step={step} load={loadMatchingV3} render={renderStep} />
  );
}

function renderStep(current: MatchingStep, s: MatchingSnapshotV3) {
  switch (current) {
    case "question":
      return <Question />;
    case "design":
      return <Design s={s} />;
    case "results":
      return <Results s={s} />;
    case "examples":
      return <Examples s={s} />;
    case "lessons":
      return <Lessons s={s} />;
  }
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={styles.block}>
      <h3 className={styles.blockTitle}>{title}</h3>
      {children}
    </section>
  );
}

/** "+0.214 [+0.150, +0.276]", or "—" when the estimate is missing. */
function gain(e: Estimate | undefined) {
  return e ? `${signed(e.mean)} ${interval(e.ci95, true)}` : "—";
}

/** "+0.204 / +0.200": Judge A / Judge B means. */
function pair(a: Estimate | undefined, b: Estimate | undefined) {
  return `${a ? signed(a.mean) : "—"} / ${b ? signed(b.mean) : "—"}`;
}

/** "0.65 CA + 0.15 category_fit + 0.10 RQ". */
function weights(w: Record<string, number> | undefined) {
  return w
    ? Object.entries(w)
        .map(([k, v]) => `${v.toFixed(2)} ${k}`)
        .join(" + ")
    : mt("m3.weightsMissing");
}

const Q_LABEL: Record<V3Question, MonasteryKey> = {
  content_fit: "m3.qContent",
  brand_overall: "m3.qBrand",
  creator_accept: "m3.qCreator",
};

// ---- Question ----

function Question() {
  const pairs = [1, 2, 3, 4, 5].map((i) => ({
    taught: `m3.taught${i}` as MonasteryKey,
    answer: `m3.answer${i}` as MonasteryKey,
  }));
  return (
    <>
      <p className={styles.lead}>{mt("m3.questionLead")}</p>
      <Block title={mt("m3.taughtTitle")}>
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>{mt("m3.colV2")}</th>
                <th>{mt("m3.colV3")}</th>
              </tr>
            </thead>
            <tbody>
              {pairs.map((p) => (
                <tr key={p.taught}>
                  <td>{mt(p.taught)}</td>
                  <td>{mt(p.answer)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Block>
      <Block title={mt("m3.askedTitle")}>
        <ul className={styles.list}>
          {(["m3.rq1", "m3.rq2", "m3.rq3", "m3.rq4", "m3.rq8"] as const).map((k) => (
            <li key={k}>{mt(k)}</li>
          ))}
        </ul>
        <p className={styles.note}>{mt("m3.deferred")}</p>
      </Block>
    </>
  );
}

// ---- Design ----

const CA_TEXT: Record<string, MonasteryKey> = {
  sub: "m3.caSub",
  best_post: "m3.caBestPost",
  format: "m3.caFormat",
  intent: "m3.caIntent",
  commercial: "m3.caCommercial",
  tags: "m3.caTags",
};

function Design({ s }: { s: MatchingSnapshotV3 }) {
  const jl = s.judge_labels;
  const w = s.arm_weights;
  const g = s.gates;
  const split = (set: "validation" | "test") => ({
    campaigns: jl.campaigns[set],
    gold: jl.sources[set].gold,
    nonGold: jl.sources[set].non_gold,
    awareness: jl.objectives[set].AWARENESS ?? 0,
    sales: jl.objectives[set].SALES ?? 0,
  });
  const phases = (["m3.phase1", "m3.phase2", "m3.phase3", "m3.phase4", "m3.phase5"] as const).map(
    (k) => mt(k),
  );
  return (
    <>
      <p className={styles.lead}>
        {mt("m3.designLead", { campaigns: jl.campaigns.validation + jl.campaigns.test })}
      </p>
      <Block title={mt("m3.phasesTitle")}>
        <StepDiagram steps={phases} label={mt("m3.phasesTitle")} />
      </Block>
      <div className={styles.twoColumns}>
        <Block title={mt("m3.dataTitle")}>
          <ul className={styles.list}>
            <li>{mt("m3.dataValidation", split("validation"))}</li>
            <li>{mt("m3.dataTest", split("test"))}</li>
            <li>
              {mt("m3.dataPairs", {
                check: count(jl.pairs.check_set),
                validation: count(jl.pairs.validation),
                test: count(jl.pairs.test),
              })}
            </li>
          </ul>
          <p className={styles.note}>{mt("m3.dataReq")}</p>
        </Block>
        <Block title={mt("m3.judgesTitle")}>
          <ul className={styles.list}>
            <li>{mt("m3.qContentFit")}</li>
            <li>{mt("m3.qBrandOverall")}</li>
            <li>{mt("m3.qCreatorAccept")}</li>
          </ul>
          <p className={styles.note}>{mt("m3.judges", { model: s.phase7_test.model_b })}</p>
        </Block>
      </div>
      <Block title={mt("m3.caTitle")}>
        <p className={styles.note}>{mt("m3.caNote", { neutral: w ? w.neutral_ca : "—" })}</p>
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>{mt("m3.colComponent")}</th>
                <th className={styles.num}>{mt("m3.colWeight")}</th>
                <th>{mt("m3.colMeasures")}</th>
              </tr>
            </thead>
            <tbody>
              {Object.keys(CA_TEXT).map((k) => (
                <tr key={k}>
                  <td className={styles.code}>{k}</td>
                  <td className={styles.num}>{w ? w.ca_components[k]?.toFixed(2) : "—"}</td>
                  <td>{mt(CA_TEXT[k])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Block>
      <>
        <Block title={mt("m3.armsTitle")}>
          <ul className={styles.list}>
            <li>{mt("m3.armB0")}</li>
            <li>
              {mt("m3.armCF1", { brand: weights(w?.cf1_brand), creator: weights(w?.cf_creator) })}
            </li>
            <li>{mt("m3.armCF2", { brand: weights(w?.cf2_brand) })}</li>
            <li>
              {mt("m3.armHY", {
                b0: w ? w.hy.b0_brand_share.toFixed(2) : "—",
                ca: w ? w.hy.ca_share.toFixed(2) : "—",
              })}
            </li>
          </ul>
          <p className={styles.note}>{mt("m3.armTerms")}</p>
          <p className={styles.note}>{mt("m3.budgetFilter", { gate: w ? w.creator_gate : "—" })}</p>
        </Block>
        <Block title={mt("m3.coldTitle")}>
          <p className={styles.text}>{mt("m3.cold")}</p>
        </Block>
      </>
      <Block title={mt("m3.gatesTitle")}>
        <ol className={styles.numbered}>
          <li>{mt("m3.gate1", { pass: g.gate_1.sampled_pass, fail: g.gate_1.all_529_fail })}</li>
          <li>
            {mt("m3.gate2", { sub: percent(g.gate_2.sub), bestPost: percent(g.gate_2.best_post) })}
          </li>
          <li>{mt("m3.gate3", { kappa: f3(g.gate_3.kappa) })}</li>
        </ol>
        <p className={styles.note}>
          {mt("m3.budgetBlind", {
            change: g.budget_blindness.mean_abs_change.toFixed(2),
            threshold: g.budget_blindness.threshold.toFixed(1),
          })}
        </p>
      </Block>
      <Block title={mt("m3.ruleTitle")}>
        <ol className={styles.numbered}>
          {(["m3.rule1", "m3.rule2", "m3.rule3", "m3.rule4", "m3.rule5"] as const).map((k) => (
            <li key={k}>{mt(k)}</li>
          ))}
        </ol>
        <p className={styles.note}>{mt("m3.ruleElse")}</p>
      </Block>
    </>
  );
}

// ---- Results ----

const SET_LABEL = {
  check_set: "m3.setCheck",
  validation: "m3.setValidation",
  test: "m3.setTest",
} as const;

const TERM_LABEL: Record<string, MonasteryKey> = {
  sub: "m3.termSub",
  best_post: "m3.termBestPost",
  format: "m3.termFormat",
  intent: "m3.termIntent",
  commercial: "m3.termCommercial",
  tags: "m3.termTags",
  category_fit: "m3.termCategoryFit",
  RQ: "m3.termRQ",
};

const JUDGE_SERIES = [
  { key: "A", label: mt("m3.seriesA"), tone: "primary" as const },
  { key: "B", label: mt("m3.seriesB"), tone: "muted" as const },
];

function both(a: Estimate | undefined, b: Estimate | undefined) {
  const values: Record<string, { mean: number; ci: [number, number] }> = {};
  if (a) values.A = { mean: a.mean, ci: a.ci95 };
  if (b) values.B = { mean: b.mean, ci: b.ci95 };
  return values;
}

function Results({ s }: { s: MatchingSnapshotV3 }) {
  const jl = s.judge_labels;
  const sel = s.selection;
  const word = (ok: boolean, yes: MonasteryKey, no: MonasteryKey) => mt(ok ? yes : no);
  return (
    <>
      <p className={styles.lead}>{mt("m3.resultsLead")}</p>
      <aside className={styles.status}>
        <p className={styles.statusTitle}>{mt("m3.verdictTitle")}</p>
        <p className={styles.text}>
          {mt("m3.verdict", {
            replicated: word(sel.replicated_on_test, "m3.replicated", "m3.notReplicated"),
            judgeB: word(sel.judge_b_rules_1_2_on_test, "m3.holds", "m3.fails"),
            cf2Rule3: word(!!sel.rule3_on_test.CF2?.A, "m3.passes", "m3.fails"),
            hyRule3: word(!!sel.rule3_on_test.HY?.A, "m3.passes", "m3.fails"),
          })}
        </p>
      </aside>

      <Block title={mt("m3.kappaTitle")}>
        <p className={styles.note}>
          {mt("m3.kappaNote", {
            check: count(jl.pairs.check_set),
            validation: count(jl.pairs.validation),
            test: count(jl.pairs.test),
          })}
        </p>
        <div className={styles.kappaGrid}>
          {kappas(s).map((k) => (
            <div key={k.question} className={styles.barGroup}>
              <p className={styles.barGroupTitle}>{mt(Q_LABEL[k.question])}</p>
              {k.sets.map((x) => (
                <div key={x.set} className={styles.barGroup}>
                  <p className={styles.barLabel}>{mt(SET_LABEL[x.set])}</p>
                  <MetricBar
                    value={x.value}
                    ci={x.ci}
                    label={`${mt(Q_LABEL[k.question])} · ${mt(SET_LABEL[x.set])}`}
                    emphasis={x.set === "test"}
                    muted={x.set === "check_set"}
                  />
                </div>
              ))}
            </div>
          ))}
        </div>
      </Block>

      <Block title={mt("m3.valTitle")}>
        <p className={styles.note}>{mt("m3.valNote", { campaigns: jl.campaigns.validation })}</p>
        <GainChart
          title={mt("m3.valTitle")}
          series={JUDGE_SERIES}
          joiner=" / "
          rows={QUESTIONS.flatMap((q) =>
            MAIN_ARMS.map((arm) => ({
              label: `${arm} · ${mt(Q_LABEL[q])}`,
              values: both(validationGain(s, arm, "A", q), validationGain(s, arm, "B", q)),
            })),
          )}
        />
      </Block>

      <Block title={mt("m3.replTitle")}>
        <p className={styles.note}>
          {mt("m3.replNote", { validation: jl.campaigns.validation, test: jl.campaigns.test })}
        </p>
        <GainChart
          title={mt("m3.replTitle")}
          series={[
            { key: "val", label: mt("m3.seriesValidation"), tone: "muted" },
            { key: "test", label: mt("m3.seriesTest"), tone: "primary" },
          ]}
          rows={cf2Replication(s).map((r) => ({
            label: mt("m3.judgeRow", { question: mt(Q_LABEL[r.question]), judge: r.judge }),
            values: {
              val: { mean: r.validation.mean, ci: r.validation.ci95 },
              test: { mean: r.test.mean, ci: r.test.ci95 },
            },
          }))}
        />
      </Block>

      <Block title={mt("m3.dropTitle")}>
        <p className={styles.note}>{mt("m3.dropNote")}</p>
        <GainChart
          title={mt("m3.dropTitle")}
          series={JUDGE_SERIES}
          joiner=" / "
          rows={dropOne(s, "content_fit").map((d) => ({
            label: mt(TERM_LABEL[d.term]),
            values: both(d.A, d.B),
          }))}
        />
      </Block>

      <HyNpBlock s={s} />

      <Block title={mt("m3.answersTitle")}>
        <Answers s={s} />
      </Block>
    </>
  );
}

function HyNpBlock({ s }: { s: MatchingSnapshotV3 }) {
  const h = s.hy_np_validation;
  if (!h) {
    return (
      <Block title={mt("m3.hynpTitle")}>
        <p className={styles.note}>{mt("m3.hynpMissing")}</p>
      </Block>
    );
  }
  const slots = h.top10_no_post_slots;
  return (
    <Block title={mt("m3.hynpTitle")}>
      <p className={styles.note}>
        {mt("m3.hynpNote", { neutral: s.arm_weights?.neutral_ca ?? "—", campaigns: h.campaigns })}
      </p>
      <GainChart
        title={mt("m3.hynpTitle")}
        series={JUDGE_SERIES}
        joiner=" / "
        rows={QUESTIONS.map((q) => ({
          label: mt(Q_LABEL[q]),
          values: both(hyNp(s, "A", q)?.hynp_vs_b0, hyNp(s, "B", q)?.hynp_vs_b0),
        }))}
      />
      <p className={styles.text}>
        {mt("m3.hynpText", {
          pairs: count(h.no_posts.pairs_replaced),
          campaigns: h.no_posts.campaigns_with_replacements,
          hy: slots.HY_warm ?? "—",
          hynp: slots["HY-NP_warm"] ?? "—",
          vsHy: gain(hyNp(s, "A", "content_fit")?.hynp_vs_hy),
          cold: gain(hyNp(s, "A", "content_fit", "all", "cold")?.hynp_vs_b0),
          rules: mt(h.rules_descriptive.passed ? "m3.passes" : "m3.fails"),
          awareness: gain(hyNp(s, "A", "content_fit", "objective:AWARENESS")?.hynp_vs_b0),
          sales: gain(hyNp(s, "A", "content_fit", "objective:SALES")?.hynp_vs_b0),
        })}
      </p>
      <p className={styles.source}>{mt("m3.hynpSource")}</p>
    </Block>
  );
}

function Answers({ s }: { s: MatchingSnapshotV3 }) {
  const q = s.questions;
  const rq1 = q.RQ1_CF1_vs_B0.validation;
  const rq1Gain = (j: "A" | "B", x: V3Question) => rq1[j]?.warm?.[x]?.ndcg10?.gain;
  const rq2 = q.RQ2_CF1_minus_CF1FI.A.warm;
  const rq3 = q.RQ3_CF2_minus_CF1.A;
  const rq4 = q.RQ4_cold_vs_normal.A.content_fit;
  const k = q.RQ8_kappa;
  const gold = q.gold_check;
  const objectives = s.judge_labels.objectives.test;
  const lines = [
    mt("m3.rq1Answer", {
      content: pair(rq1Gain("A", "content_fit"), rq1Gain("B", "content_fit")),
      brand: pair(rq1Gain("A", "brand_overall"), rq1Gain("B", "brand_overall")),
      creator: pair(rq1Gain("A", "creator_accept"), rq1Gain("B", "creator_accept")),
    }),
    mt("m3.rq2Answer", { content: gain(rq2.content_fit), brand: gain(rq2.brand_overall) }),
    mt("m3.rq3Answer", {
      brand: gain(rq3.warm.brand_overall),
      creator: gain(rq3.warm.creator_accept),
      coldCreator: gain(rq3.cold.creator_accept),
    }),
    mt("m3.rq4Answer", {
      cold: signed(rq4.cold_gain.mean),
      normal: signed(rq4.normal_gain.mean),
      ratio: (rq4.cold_gain.mean / rq4.normal_gain.mean).toFixed(2),
      diff: gain(rq4.cold_minus_normal),
    }),
    mt("m3.rq8Answer", {
      check: f3(k.check_set.content_fit.quadratic_kappa),
      validation: f3(k.validation.content_fit.quadratic_kappa),
      test: f3(k.test.content_fit.quadratic_kappa),
    }),
    mt("m3.goldAnswer", {
      a: gain(gold.ndcg10_gold_minus_derived.A.content_fit),
      b: signed(gold.ndcg10_gold_minus_derived.B.content_fit.mean),
      campaigns: gold.campaigns,
      shared: gold.top10_overlap.full_list_shared.toFixed(1),
    }),
    mt("m3.segmentsAnswer", {
      awareness: gain(testGain(s, "CF2", "A", "content_fit", "objective:AWARENESS")),
      awarenessN: objectives.AWARENESS ?? "—",
      sales: gain(testGain(s, "CF2", "A", "content_fit", "objective:SALES")),
      salesN: objectives.SALES ?? "—",
      hySales: gain(testGain(s, "HY", "A", "content_fit", "objective:SALES")),
    }),
  ];
  return (
    <ul className={styles.list}>
      {lines.map((l) => (
        <li key={l}>{l}</li>
      ))}
    </ul>
  );
}

// ---- Examples ----

function Examples({ s }: { s: MatchingSnapshotV3 }) {
  const np = s.phase7_test.cf2_np;
  const k = s.questions.RQ8_kappa.test;
  const report: { title: MonasteryKey; text: MonasteryKey; Icon: typeof Ban }[] = [
    { title: "m3.ex1Title", text: "m3.ex1", Icon: TrendingUp },
    { title: "m3.ex2Title", text: "m3.ex2", Icon: UserX },
    { title: "m3.ex3Title", text: "m3.ex3", Icon: Ban },
  ];
  const mechanisms: { title: MonasteryKey; text: string; Icon: typeof Ban }[] = [
    {
      title: "m3.ex4Title",
      text: mt("m3.ex4", {
        pairs: count(np.pairs_replaced),
        campaigns: np.campaigns_with_replacements,
        cf2: np.cf2_top10_no_post_slots_warm,
        np: np.cf2np_top10_no_post_slots_warm,
      }),
      Icon: ScanSearch,
    },
    {
      title: "m3.ex5Title",
      text: mt("m3.ex5", {
        content: f3(k.content_fit.quadratic_kappa),
        brand: f3(k.brand_overall.quadratic_kappa),
      }),
      Icon: MessageSquareWarning,
    },
  ];
  const viewer: { title: MonasteryKey; text: MonasteryKey; Icon: typeof Ban }[] = [
    { title: "m3.v1Title", text: "m3.v1", Icon: Shuffle },
    { title: "m3.v2Title", text: "m3.v2", Icon: PackageX },
    { title: "m3.v3Title", text: "m3.v3", Icon: Scale },
  ];
  const card = (title: MonasteryKey, text: string, Icon: typeof Ban) => (
    <article key={title} className={styles.card}>
      <h3 className={styles.cardTitle}>
        <Icon className={styles.cardIcon} aria-hidden />
        {mt(title)}
      </h3>
      <p className={styles.text}>{text}</p>
    </article>
  );
  return (
    <>
      <p className={styles.lead}>{mt("m3.examplesLead")}</p>
      <div className={styles.cards}>{report.map((e) => card(e.title, mt(e.text), e.Icon))}</div>
      <p className={styles.source}>{mt("m3.exSource")}</p>
      <div className={styles.twoColumns}>
        {mechanisms.map((e) => card(e.title, e.text, e.Icon))}
      </div>
      <Block title={mt("m3.viewerTitle")}>
        <p className={styles.note}>{mt("m3.viewerLabel")}</p>
        <p className={styles.text}>{mt("m3.viewerSummary")}</p>
      </Block>
      <div className={styles.cards}>{viewer.map((e) => card(e.title, mt(e.text), e.Icon))}</div>
    </>
  );
}

// ---- Lessons ----

function Lessons({ s }: { s: MatchingSnapshotV3 }) {
  const drop = s.questions.dimensions_validation.drop_one;
  const finalHref = routeHash({ kind: "experiment", id: "final", step: "question" });
  return (
    <>
      <p className={styles.lead}>{mt("m3.lessonsLead")}</p>
      <div className={styles.twoColumns}>
        <Block title={mt("m3.workedTitle")}>
          <ul className={styles.list}>
            <li>
              {mt("m3.worked1", {
                kappa: f3(s.questions.RQ8_kappa.test.content_fit.quadratic_kappa),
              })}
            </li>
            <li>
              {mt("m3.worked2", {
                gold: gain(s.questions.gold_check.ndcg10_gold_minus_derived.A.content_fit),
              })}
            </li>
            <li>
              {mt("m3.worked3", {
                test: gain(testGain(s, "CF2", "A", "content_fit")),
                cold: gain(testGain(s, "CF2", "A", "content_fit", "all", "cold")),
              })}
            </li>
          </ul>
        </Block>
        <Block title={mt("m3.notTitle")}>
          <ul className={styles.list}>
            <li>
              {mt("m3.not1", {
                cf2: gain(testGain(s, "CF2", "A", "creator_accept")),
                hy: gain(testGain(s, "HY", "A", "creator_accept")),
              })}
            </li>
            <li>
              {mt("m3.not2", {
                commercial: gain(drop["-commercial"]?.ndcg10_vs_cf2.A.content_fit),
                format: gain(drop["-format"]?.ndcg10_vs_cf2.A.content_fit),
              })}
            </li>
          </ul>
        </Block>
      </div>
      <Block title={mt("m3.limitsTitle")}>
        <ul className={styles.list}>
          <li>{mt("m3.limit1")}</li>
          <li>{mt("m3.limit2")}</li>
          <li>{mt("m3.limit3", { sales: s.judge_labels.objectives.test.SALES ?? "—" })}</li>
          <li>{mt("m3.limit4")}</li>
        </ul>
      </Block>
      <a href={finalHref} className={styles.nextLink}>
        {mt("m3.finalLink")}
        <ArrowRight className={styles.cardIcon} aria-hidden />
      </a>
    </>
  );
}
