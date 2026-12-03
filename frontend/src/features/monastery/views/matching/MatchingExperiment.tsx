import { ArrowLeft, ArrowRight } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import { StoryLine } from "../../components/StoryLine";
import { experimentCard } from "../../data/catalog";
import { MATCHING_STEPS, routeHash, type MatchingStep } from "../../data/routes";
import type { MatchingId } from "../../data/matchingSnapshots";
import { mt } from "../../strings";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./MatchingExperiment.module.scss";

/**
 * A matching experiment page (design §3): the story line, the experiment's question, then one
 * step at a time — Question → Design → Results → Examples → Lessons — with a step indicator and
 * previous / next. Each experiment supplies its snapshot loader and what each step shows.
 */
export function MatchingExperiment<S>({
  id,
  step,
  load,
  render,
}: {
  id: MatchingId;
  step: MatchingStep;
  load: () => Promise<S>;
  render: (step: MatchingStep, snapshot: S) => ReactNode;
}) {
  const card = experimentCard(id);
  const [snapshot, setSnapshot] = useState<S | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    load()
      .then((s) => live && setSnapshot(s))
      .catch((e: Error) => live && setError(e));
    return () => {
      live = false;
    };
  }, [load, attempt]);

  const index = MATCHING_STEPS.indexOf(step);
  const prev = index > 0 ? MATCHING_STEPS[index - 1] : null;
  const next = index < MATCHING_STEPS.length - 1 ? MATCHING_STEPS[index + 1] : null;
  const href = (s: MatchingStep) => routeHash({ kind: "experiment", id, step: s });

  return (
    <div className={styles.root}>
      <StoryLine current={id} />

      <header className={styles.header}>
        <h2 className={styles.title}>{mt(card.title)}</h2>
        <p className={styles.question}>{mt(card.question)}</p>
      </header>

      <nav aria-label={mt("matching.steps")} className={styles.steps}>
        <ol className={styles.stepList}>
          {MATCHING_STEPS.map((s, i) => (
            <li key={s} className={styles.stepItem}>
              <a
                href={href(s)}
                aria-current={s === step ? "step" : undefined}
                className={mergeClassProp(
                  styles.step,
                  s === step && styles.stepCurrent,
                  i < index && styles.stepDone,
                )}
              >
                <span className={styles.stepNumber}>{i + 1}</span>
                {mt(`matching.${s}`)}
              </a>
            </li>
          ))}
        </ol>
      </nav>

      <section className={styles.body} aria-live="polite">
        {error && (
          <ErrorScreen
            error={error}
            title={mt("matching.loadFailed")}
            onRetry={() => setAttempt((a) => a + 1)}
          />
        )}
        {!error && !snapshot && <PageLoader label={mt("matching.loading")} />}
        {snapshot && render(step, snapshot)}
      </section>

      <footer className={styles.pager}>
        {prev ? (
          <a href={href(prev)} className={styles.pagerLink}>
            <ArrowLeft className={styles.pagerIcon} aria-hidden />
            {mt(`matching.${prev}`)}
          </a>
        ) : (
          <span />
        )}
        <span className={styles.pagerCount}>
          {mt("matching.stepOf", { n: index + 1, total: MATCHING_STEPS.length })}
        </span>
        {next ? (
          <a href={href(next)} className={styles.pagerLink}>
            {mt(`matching.${next}`)}
            <ArrowRight className={styles.pagerIcon} aria-hidden />
          </a>
        ) : (
          <span />
        )}
      </footer>
    </div>
  );
}
