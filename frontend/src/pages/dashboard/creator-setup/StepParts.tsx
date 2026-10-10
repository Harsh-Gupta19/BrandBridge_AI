import { Check, ChevronRight } from "lucide-react";
import { Fragment } from "react";
import { Link } from "react-router-dom";

import { pathForStep, type SetupSectionConfig } from "@/features/creators/setup/setupFlow";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import type { CreatorProfile, CreatorSetupStep } from "@/services/Creators/types";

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
      className="flex flex-wrap items-center gap-2"
    >
      <span className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
        {trans("creatorSetup.thisStep")}
      </span>
      {parts.map((part, index) => {
        const isCurrent = part.step === step;
        const isDone = !isCurrent && Boolean(profile?.completed_steps.includes(part.step));
        const pillClass = cn(
          "inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs font-medium transition-colors",
          isCurrent && "border-foreground bg-foreground text-background",
          isDone && "border-success/30 bg-success/10 text-success hover:bg-success/15",
          !isCurrent && !isDone && "text-muted-foreground hover:bg-muted",
        );
        const marker = isDone ? (
          <Check className="size-3.5" aria-hidden />
        ) : (
          <span
            className={cn(
              "flex size-4 items-center justify-center rounded-full text-[0.65rem]",
              isCurrent ? "bg-background text-foreground" : "border",
            )}
          >
            {index + 1}
          </span>
        );

        return (
          <Fragment key={part.step}>
            {index > 0 ? (
              <ChevronRight className="size-3.5 text-muted-foreground" aria-hidden />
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
