import { Check } from "lucide-react";
import { Fragment } from "react";
import { Link } from "react-router-dom";

import { trans } from "@/i18n";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

// Same look as the creator setup stepper: its styles are reused as they are.
import styles from "@/pages/dashboard/creator-setup/SetupStepper.module.scss";

export type StepperItem = {
  key: string;
  number: number;
  title: string;
  /** "about 3 min". Left out on short flows (the campaign's Describe → Confirm → Shape). */
  time?: string;
  /** The section is complete: a tick, and a green line to the next one. */
  done: boolean;
  current: boolean;
  /** Set when the step can be opened from here. */
  href?: string;
};

// Numbered steps joined by lines that turn green once the step before is done. Used by creator
// setup, brand setup and the new-campaign flow. On small screens only the current title shows.
export function Stepper({ items, label }: { items: StepperItem[]; label: string }) {
  return (
    <nav aria-label={label} className={styles.root}>
      <ol className={styles.steps}>
        {items.map((item, index) => {
          const showDone = item.done && !item.current;
          const content = (
            <>
              <span
                className={mergeClassProp(
                  styles.number,
                  showDone && styles.numberDone,
                  item.current && styles.numberCurrent,
                  !showDone && !item.current && styles.numberUpcoming,
                )}
              >
                {showDone ? <Check className={common.iconSmall} aria-hidden /> : item.number}
              </span>
              <span
                className={mergeClassProp(styles.text, !item.current && styles.textCollapsible)}
              >
                <span
                  className={mergeClassProp(styles.title, item.current && styles.titleCurrent)}
                >
                  {item.title}
                  {showDone ? (
                    <span className={common.srOnly}>, {trans("creatorSetup.completed")}</span>
                  ) : null}
                </span>
                {item.time ? <span className={common.hint}>{item.time}</span> : null}
              </span>
            </>
          );

          return (
            <Fragment key={item.key}>
              {index > 0 ? (
                <li
                  aria-hidden
                  className={mergeClassProp(
                    styles.connector,
                    items[index - 1].done && styles.connectorDone,
                  )}
                />
              ) : null}
              <li className={styles.step}>
                {item.href && !item.current ? (
                  <Link to={item.href} className={mergeClassProp(styles.stepContent, styles.stepLink)}>
                    {content}
                  </Link>
                ) : (
                  <span
                    className={styles.stepContent}
                    aria-current={item.current ? "step" : undefined}
                  >
                    {content}
                  </span>
                )}
              </li>
            </Fragment>
          );
        })}
      </ol>
    </nav>
  );
}
