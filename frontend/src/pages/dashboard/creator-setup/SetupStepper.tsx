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
import { cn } from "@/lib/utils";
import { type CreatorProfile, CreatorSetupSection, SectionStatus } from "@/services/Creators/types";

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
      className="rounded-xl bg-card ring-1 ring-foreground/10"
    >
      <ol className="flex items-center gap-2 px-4 py-3">
        {SETUP_SECTIONS.map(({ section, number, titleKey, timeKey }, index) => {
          const isCurrent = section === currentSection;
          const isDone = !isCurrent && sectionStatus(profile, section) === SectionStatus.Done;
          // Locked until a social account is connected.
          const reachable = isStepUnlocked(firstStepOf(section), profile);

          const content = (
            <>
              <span
                className={cn(
                  "flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                  isDone && "bg-success text-success-foreground",
                  isCurrent && "bg-foreground text-background",
                  !isDone && !isCurrent && "border border-input text-muted-foreground",
                )}
              >
                {isDone ? <Check className="size-3.5" aria-hidden /> : number}
              </span>
              <span className={cn("grid leading-tight", !isCurrent && "max-sm:sr-only")}>
                <span
                  className={cn("text-sm", isCurrent ? "font-semibold" : "text-muted-foreground")}
                >
                  {trans(titleKey)}
                  {isDone ? (
                    <span className="sr-only">, {trans("creatorSetup.completed")}</span>
                  ) : null}
                </span>
                <span className="text-xs text-muted-foreground">{trans(timeKey)}</span>
              </span>
            </>
          );

          return (
            <Fragment key={section}>
              {index > 0 ? (
                <li
                  aria-hidden
                  className={cn(
                    "h-px min-w-4 flex-1",
                    sectionStatus(profile, SETUP_SECTIONS[index - 1].section) === SectionStatus.Done
                      ? "bg-success"
                      : "bg-border",
                  )}
                />
              ) : null}
              <li className="shrink-0">
                {reachable && !isCurrent ? (
                  <Link
                    to={pathForStep(firstStepOf(section))}
                    className="flex items-center gap-2 rounded-lg p-1 transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
                  >
                    {content}
                  </Link>
                ) : (
                  <span
                    className="flex items-center gap-2 p-1"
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
