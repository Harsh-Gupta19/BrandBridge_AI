import { Check, ChevronRight } from "lucide-react";
import { Fragment } from "react";
import { Link } from "react-router-dom";

import { pathForStep, type SetupSectionConfig } from "@/features/creators/setup/setupFlow";
import { trans } from "@/i18n";
import type { CreatorProfile, CreatorSetupStep } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./StepParts.module.scss";

type StepPartsProps = {
  parts: SetupSectionConfig["parts"];
  step: CreatorSetupStep;
  profile: CreatorProfile | null;
};

// The small "This step: 1 Basics › 2 What you create" indicator for two-part steps.
export function StepParts({ parts, step, profile }: StepPartsProps) {
  return (
    <nav
      aria-label={trans("creatorSetup.partsLabel")}
      className={common.rowWrap}
    >
      <span className={common.eyebrow}>
        {trans("creatorSetup.thisStep")}
      </span>
      {parts.map((part, index) => {
        const isCurrent = part.step === step;
        const isDone = !isCurrent && Boolean(profile?.completed_steps.includes(part.step));
        const pillClass = mergeClassProp(
          styles.pill,
          isCurrent && styles.pillCurrent,
          isDone && styles.pillDone,
          !isCurrent && !isDone && styles.pillUpcoming,
        );
        const marker = isDone ? (
          <Check className={common.iconSmall} aria-hidden />
        ) : (
          <span
            className={mergeClassProp(
              styles.number,
              isCurrent ? styles.numberCurrent : styles.numberUpcoming,
            )}
          >
            {index + 1}
          </span>
        );

        return (
          <Fragment key={part.step}>
            {index > 0 ? (
              <ChevronRight className={styles.separator} aria-hidden />
            ) : null}
            {isCurrent || !profile ? (
              <span className={pillClass} aria-current={isCurrent ? "step" : undefined}>
                {marker}
                {trans(part.labelKey)}
              </span>
            ) : (
              <Link to={pathForStep(part.step)} className={pillClass}>
                {marker}
                {trans(part.labelKey)}
              </Link>
            )}
          </Fragment>
        );
      })}
    </nav>
  );
}
