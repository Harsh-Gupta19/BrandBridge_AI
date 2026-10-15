import { Stepper } from "@/components/setup/Stepper";
import {
  firstStepOf,
  isStepUnlocked,
  pathForStep,
  SETUP_SECTIONS,
  sectionStatus,
} from "@/features/creators/setup/setupFlow";
import { trans } from "@/i18n";
import { type CreatorProfile, CreatorSetupSection, SectionStatus } from "@/services/Creators/types";

type SetupStepperProps = {
  profile: CreatorProfile | null;
  currentSection: CreatorSetupSection;
};

// The four creator setup steps with time hints. Steps after "Connect accounts" become links once
// a social account is connected.
export function SetupStepper({ profile, currentSection }: SetupStepperProps) {
  return (
    <Stepper
      label={trans("setup.stepperLabel")}
      items={SETUP_SECTIONS.map(({ section, number, titleKey, timeKey }) => ({
        key: section,
        number,
        title: trans(titleKey),
        time: trans(timeKey),
        done: sectionStatus(profile, section) === SectionStatus.Done,
        current: section === currentSection,
        // Locked until a social account is connected.
        href: isStepUnlocked(firstStepOf(section), profile)
          ? pathForStep(firstStepOf(section))
          : undefined,
      }))}
    />
  );
}
