import { Hourglass } from "lucide-react";

import { StoryLine } from "../components/StoryLine";
import { experimentCard } from "../data/catalog";
import type { ExperimentId } from "../data/routes";
import { mt } from "../strings";

import styles from "./PlaceholderPage.module.scss";

/** A matching experiment or the final choice, before its pages are built (phases 2 and 3). */
export function ExperimentPlaceholder({ id }: { id: Exclude<ExperimentId, "content"> }) {
  const card = experimentCard(id);
  return (
    <div className={styles.root}>
      <StoryLine current={id} />
      <header className={styles.header}>
        <h2 className={styles.title}>{mt(card.title)}</h2>
        <p className={styles.question}>{mt(card.question)}</p>
        <p className={styles.verdict}>{mt(card.verdict)}</p>
      </header>
      <div className={styles.notice}>
        <Hourglass className={styles.noticeIcon} aria-hidden />
        <div className={styles.noticeText}>
          <p className={styles.noticeTitle}>{mt("soon.title")}</p>
          <p className={styles.noticeBody}>
            {mt(card.comingIn === 3 ? "soon.phase3" : "soon.phase2")}
          </p>
        </div>
      </div>
    </div>
  );
}
