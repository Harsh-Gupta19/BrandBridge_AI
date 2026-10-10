import { ArrowRight, Circle, CircleCheck, CircleDashed, Timer } from "lucide-react";
import { Link } from "react-router-dom";

import { CompletenessBar } from "@/components/CompletenessBar";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuthStore } from "@/features/auth/authStore";
import { formatDateTime, initials } from "@/features/creators/setup/format";
import {
  completenessScore,
  firstStepOf,
  nextOpenSection,
  isStepUnlocked,
  pathForStep,
  PUBLISH_THRESHOLD,
  resumeStep,
  SETUP_SECTIONS,
  sectionStatus,
} from "@/features/creators/setup/setupFlow";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import { cn } from "@/lib/utils";
import {
  type CreatorProfile,
  CreatorProfileStatus,
  CreatorSetupSection,
  CreatorSetupStep,
  SectionStatus,
} from "@/services/Creators/types";

const checklistKeys: Record<CreatorSetupSection, TranslationKey> = {
  [CreatorSetupSection.Connect]: "home.creator.checklist.connect",
  [CreatorSetupSection.Profile]: "home.creator.checklist.profile",
  [CreatorSetupSection.Rates]: "home.creator.checklist.rates",
  [CreatorSetupSection.Values]: "home.creator.checklist.values",
};

const statusIcon = {
  [SectionStatus.Done]: <CircleCheck className="size-4 text-success" aria-hidden />,
  [SectionStatus.InProgress]: <CircleDashed className="size-4 text-warning" aria-hidden />,
  [SectionStatus.NotStarted]: <Circle className="size-4 text-muted-foreground" aria-hidden />,
};

type CreatorSetupCardProps = {
  profile: CreatorProfile | null;
  email: string;
};

export function CreatorSetupCard({ profile, email }: CreatorSetupCardProps) {
  const setActiveRole = useAuthStore((state) => state.setActiveRole);
  const { navigateTo } = useAppNavigate();

  const status = profile?.status ?? CreatorProfileStatus.NotStarted;
  const score = completenessScore(profile);
  const threshold = profile?.completeness.publish_threshold ?? PUBLISH_THRESHOLD;
  const percent = Math.round(score * 100);
  const next = nextOpenSection(profile);
  const doneCount = SETUP_SECTIONS.filter(
    ({ section }) => sectionStatus(profile, section) === SectionStatus.Done,
  ).length;

  const target =
    status === CreatorProfileStatus.Published ? CreatorSetupStep.Review : resumeStep(profile);
  const open = (step: CreatorSetupStep) => {
    setActiveRole("CREATOR");
    navigateTo(pathForStep(step));
  };

  const action =
    status === CreatorProfileStatus.Published
      ? trans("home.creator.review")
      : profile
        ? trans("home.creator.continue")
        : trans("home.creator.start");

  const footnote =
    status === CreatorProfileStatus.Published
      ? trans("home.creator.live")
      : !profile
        ? trans("home.creator.startsWith")
        : score >= threshold
          ? trans("home.creator.canPublish")
          : trans("home.creator.toPublish", { points: Math.round((threshold - score) * 100) });

  const badge = {
    [CreatorProfileStatus.NotStarted]: (
      <Badge variant="secondary">{trans("home.status.notStarted")}</Badge>
    ),
    [CreatorProfileStatus.Draft]: (
      <Badge className="bg-warning/15 text-warning">{trans("home.status.inProgress")}</Badge>
    ),
    [CreatorProfileStatus.Published]: (
      <Badge className="bg-success/15 text-success">{trans("home.status.published")}</Badge>
    ),
  }[status];

  return (
    <Card className="[--card-spacing:--spacing(6)]">
      <CardHeader className="grid-cols-[auto_1fr_auto] items-center gap-x-3">
        <Avatar size="lg" className="row-span-2">
          {profile?.profile_image_url ? (
            <AvatarImage src={profile.profile_image_url} alt="" />
          ) : null}
          <AvatarFallback className="bg-success font-semibold text-success-foreground">
            {initials(profile?.display_name || email.split("@")[0])}
          </AvatarFallback>
        </Avatar>
        <h2 className="font-heading text-lg font-semibold">
          {profile?.display_name
            ? trans("home.creator.titleNamed", { name: profile.display_name })
            : trans("home.creator.title")}
        </h2>
        <div className="row-span-2 self-start">{badge}</div>
        <p className="text-sm text-muted-foreground">
          {profile
            ? `${trans("home.creator.stepsDone", { done: doneCount, total: SETUP_SECTIONS.length })} · ${trans("home.creator.lastEdited", { when: formatDateTime(profile.updated_at) })}`
            : trans("home.creator.notStartedHint")}
        </p>
      </CardHeader>

      <CardContent className="grid flex-1 content-start gap-4">
        <div className="grid gap-2">
          <p className="flex items-baseline gap-2">
            <span className="font-heading text-3xl font-bold">{percent}%</span>
            <span className="text-sm text-muted-foreground">
              {trans("home.percentComplete", { threshold: Math.round(threshold * 100) })}
            </span>
          </p>
          <CompletenessBar
            score={score}
            threshold={threshold}
            label={trans("creatorSetup.meter.title")}
          />
        </div>

        <ul className="grid gap-1" aria-label={trans("home.checklistLabel")}>
          {SETUP_SECTIONS.map(({ section, titleKey }) => {
            const sectionState = sectionStatus(profile, section);
            const isNext = section === next && status !== CreatorProfileStatus.Published;
            const reachable = isStepUnlocked(firstStepOf(section), profile);
            const row = (
              <>
                {isNext && sectionState === SectionStatus.NotStarted ? (
                  <CircleDashed className="size-4 text-primary" aria-hidden />
                ) : (
                  statusIcon[sectionState]
                )}
                <span
                  className={cn(
                    "flex-1",
                    sectionState === SectionStatus.Done && "text-muted-foreground line-through",
                    isNext && "font-medium",
                  )}
                >
                  {trans(checklistKeys[section])}
                </span>
                {isNext ? <Badge>{trans("home.next")}</Badge> : null}
                <span className="hidden text-xs text-muted-foreground sm:inline">
                  {trans(titleKey)}
                </span>
              </>
            );
            return (
              <li key={section}>
                {reachable ? (
                  <Link
                    to={pathForStep(firstStepOf(section))}
                    onClick={() => setActiveRole("CREATOR")}
                    className={cn(
                      "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
                      isNext && "bg-accent hover:bg-accent",
                    )}
                  >
                    {row}
                  </Link>
                ) : (
                  <div className="flex items-center gap-3 px-3 py-2.5 text-sm">{row}</div>
                )}
              </li>
            );
          })}
        </ul>

        {!profile ? (
          <p className="flex items-center gap-2 rounded-lg bg-muted px-3 py-2 text-xs text-muted-foreground">
            <Timer className="size-4" aria-hidden />
            {trans("home.creator.timeHint")}
          </p>
        ) : null}
      </CardContent>

      <CardFooter className="justify-between gap-3">
        <Button
          size="lg"
          className="bg-success text-success-foreground hover:bg-success/90"
          onClick={() => open(target)}
        >
          {action}
          <ArrowRight data-icon="inline-end" />
        </Button>
        <span className="text-xs text-muted-foreground">{footnote}</span>
      </CardFooter>
    </Card>
  );
}

export function CreatorSetupCardSkeleton() {
  return (
    <Card className="[--card-spacing:--spacing(6)]" aria-busy>
      <CardHeader className="grid-cols-[auto_1fr] items-center gap-x-3">
        <Skeleton className="row-span-2 size-10 rounded-full" />
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-4 w-64" />
      </CardHeader>
      <CardContent className="grid gap-4">
        <Skeleton className="h-9 w-40" />
        <Skeleton className="h-1.5 w-full" />
        {SETUP_SECTIONS.map(({ section }) => (
          <Skeleton key={section} className="h-9 w-full" />
        ))}
      </CardContent>
    </Card>
  );
}
