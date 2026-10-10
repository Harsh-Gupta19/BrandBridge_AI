import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { getPasswordStrength } from "./passwordStrength";

import styles from "./PasswordStrengthMeter.module.scss";

const SEGMENTS = 4;

// Index = strength score (0–4).
const toneByScore = [styles.weak, styles.weak, styles.fair, styles.strong, styles.strong];
const fillByScore = ["", styles.fillWeak, styles.fillFair, styles.fillStrong, styles.fillStrong];

interface PasswordStrengthMeterProps {
  password: string;
}

export const PasswordStrengthMeter = ({ password }: PasswordStrengthMeterProps) => {
  if (!password) return null;

  const { score, level } = getPasswordStrength(password);
  const label = trans(`auth.strength.${level}`);

  return (
    <div
      role="meter"
      aria-label={trans("auth.strength.label")}
      aria-valuemin={0}
      aria-valuemax={SEGMENTS}
      aria-valuenow={score}
      aria-valuetext={label}
      className={styles.root}
    >
      <div className={styles.segments}>
        {Array.from({ length: SEGMENTS }, (_, i) => (
          <span
            key={i}
            className={mergeClassProp(styles.segment, i < score && fillByScore[score])}
          />
        ))}
      </div>
      <span className={mergeClassProp(styles.label, toneByScore[score])}>{label}</span>
    </div>
  );
};
