import { Check } from "lucide-react";
import { Fragment } from "react";
import { Link } from "react-router-dom";

import {
  firstStepOf,
  isStepUnlocked,
  pathForStep,
  SETUP_SECTIONS,
  sectionStatus,
} from "@/features/creators/setup/setupFlow";
import { trans } from "@/i18n";
import { type CreatorProfile, CreatorSetupSection, SectionStatus } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./SetupStepper.module.scss";

type SetupStepperProps = {
  profile: CreatorProfile | null;
  currentSection: CreatorSetupSection;
};

// The four setup steps with time hints. Steps after "Connect accounts" become links once a
// social account is connected.
export function SetupStepper({ profile, currentSection }: SetupStepperProps) {
  return (
    <nav
      aria-label={trans("creatorSetup.stepperLabel")}
      className={styles.root}
    >
      <ol className={styles.steps}>
        {SETUP_SECTIONS.map(({ section, number, titleKey, timeKey }, index) => {
          const isCurrent = section === currentSection;
          const isDone = !isCurrent && sectionStatus(profile, section) === SectionStatus.Done;
          // Locked until a social account is connected.
          const reachable = isStepUnlocked(firstStepOf(section), profile);

          const content = (
            <>
              <span
                className={mergeClassProp(
                  styles.number,
                  isDone && styles.numberDone,
                  isCurrent && styles.numberCurrent,
                  !isDone && !isCurrent && styles.numberUpcoming,
                )}
              >
                {isDone ? <Check className={common.iconSmall} aria-hidden /> : number}
              </span>
              <span className={mergeClassProp(styles.text, !isCurrent && styles.textCollapsible)}>
                <span className={mergeClassProp(styles.title, isCurrent && styles.titleCurrent)}>
                  {trans(titleKey)}
                  {isDone ? (
                    <span className={common.srOnly}>, {trans("creatorSetup.completed")}</span>
                  ) : null}
                </span>
                <span className={common.hint}>{trans(timeKey)}</span>
              </span>
            </>
          );

          return (
            <Fragment key={section}>
              {index > 0 ? (
                <li
                  aria-hidden
                  className={mergeClassProp(
                    styles.connector,
                    sectionStatus(profile, SETUP_SECTIONS[index - 1].section) ===
                      SectionStatus.Done && styles.connectorDone,
                  )}
                />
              ) : null}
              <li className={styles.step}>
                {reachable && !isCurrent ? (
                  <Link
                    to={pathForStep(firstStepOf(section))}
                    className={mergeClassProp(styles.stepContent, styles.stepLink)}
                  >
                    {content}
                  </Link>
                ) : (
                  <span
                    className={styles.stepContent}
                    aria-current={isCurrent ? "step" : undefined}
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
