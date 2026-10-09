import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

import { getPasswordStrength } from "./passwordStrength";

const SEGMENTS = 4;

const toneByScore = [
  "text-destructive",
  "text-destructive",
  "text-warning",
  "text-success",
  "text-success",
];
const fillByScore = ["", "bg-destructive", "bg-warning", "bg-success", "bg-success"];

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
      className="flex items-center gap-3"
    >
      <div className="grid flex-1 grid-cols-4 gap-1.5">
        {Array.from({ length: SEGMENTS }, (_, i) => (
          <span
            key={i}
            className={cn("h-1 rounded-full bg-border", i < score && fillByScore[score])}
          />
        ))}
      </div>
      <span className={cn("text-sm font-medium", toneByScore[score])}>{label}</span>
    </div>
  );
};
