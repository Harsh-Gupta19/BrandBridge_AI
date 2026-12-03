import { STORY_LINE, experimentCard } from "../data/catalog";
import type { ExperimentId } from "../data/routes";
import { routeHash } from "../data/routes";
import { mt } from "../strings";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./StoryLine.module.scss";

/** The thin v1 → v2 → v3 → Final choice line at the top of each matching page (design §3). */
export function StoryLine({ current }: { current: ExperimentId }) {
  return (
    <nav aria-label={mt("story.label")} className={styles.root}>
      <ol className={styles.list}>
        {STORY_LINE.map((id) => {
          const card = experimentCard(id);
          const here = id === current;
          return (
            <li key={id} className={styles.item}>
              <a
                href={routeHash(card.route)}
                aria-current={here ? "step" : undefined}
                className={mergeClassProp(styles.step, here && styles.stepCurrent)}
              >
                <span
                  className={mergeClassProp(styles.dot, here && styles.dotCurrent)}
                  aria-hidden
                />
                {mt(card.title)}
              </a>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
