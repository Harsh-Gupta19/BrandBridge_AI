import { ArrowRight, CircleAlert, EyeOff, Lock, Rocket } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldLabel,
  FieldTitle,
} from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { formatDate } from "@/features/creators/setup/format";
import {
  canPublish,
  firstStepOf,
  pathForStep,
  PUBLISH_THRESHOLD,
  SETUP_SECTIONS,
  sectionStatus,
} from "@/features/creators/setup/setupFlow";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import { cn } from "@/lib/utils";
import { CreatorProfileStatus, CreatorSetupStep, SectionStatus } from "@/services/Creators/types";
import { formatCurrency } from "@/utils/formatCurrency";

import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";
import { CreatorCardPreview } from "./CreatorCardPreview";

import styles from "./ReviewPage.module.scss";

// B09 · Values & publish, part 2: the exact card brands will see, what stays private, and the
// one save that makes the profile visible.
export function ReviewPage() {
  const { profile, goToStep } = useCreatorSetup();
  const { navigateTo } = useAppNavigate();
  const [discoverable, setDiscoverable] = useState(
    profile?.status === CreatorProfileStatus.Published ? profile.is_discoverable : true,
  );
  const wasPublished = profile?.status === CreatorProfileStatus.Published;

  const publish = useSaveStep({
    onSaved: (saved) => {
      if (saved.status !== CreatorProfileStatus.Published) return;
      toast.success(
        wasPublished
          ? trans("creatorSetup.review.savedToast")
          : trans("creatorSetup.review.publishedToast"),
      );
      navigateTo(paths.dashboard.home);
    },
  });

  if (!profile) return null;

  const ready = canPublish(profile);
  const threshold = Math.round((profile.completeness.publish_threshold ?? PUBLISH_THRESHOLD) * 100);
  const unfinished = SETUP_SECTIONS.filter(
    ({ section }) => sectionStatus(profile, section) !== SectionStatus.Done,
  );
  const prefs = profile.preferences;

  const hidden: string[] = [
    prefs.min_rate_inr != null
      ? trans("creatorSetup.review.hidden.minimum", { amount: formatCurrency(prefs.min_rate_inr) })
      : trans("creatorSetup.review.hidden.minimumEmpty"),
    trans("creatorSetup.review.hidden.excluded", { count: prefs.excluded_categories.length }),
    trans("creatorSetup.review.hidden.contact"),
    trans("creatorSetup.review.hidden.blocked"),
    trans("creatorSetup.review.hidden.declined"),
    trans("creatorSetup.review.hidden.notes"),
  ];

  const onPublish = () =>
    void publish.execute({
      setup_step: CreatorSetupStep.Review,
      profile: { is_discoverable: discoverable },
      publish: true,
    });

  const finishKey = (titleKey: TranslationKey) =>
    trans("creatorSetup.review.ready.finish", { section: trans(titleKey) });

  return (
    <div className={cn(styles.root)}>
      <SetupColumns
        aside={
          <Card size="sm" className="[--card-spacing:--spacing(5)]">
            <CardHeader>
              <CardTitle className="text-base">
                {wasPublished
                  ? trans("creatorSetup.review.ready.liveTitle")
                  : ready
                    ? trans("creatorSetup.review.ready.title")
                    : trans("creatorSetup.review.ready.notReadyTitle")}
              </CardTitle>
              <CardDescription>
                {wasPublished
                  ? trans("creatorSetup.review.ready.liveBody", {
                      date: formatDate(profile.published_at),
                    })
                  : ready
                    ? trans("creatorSetup.review.ready.body", { threshold })
                    : trans("creatorSetup.review.ready.notReadyBody", { threshold })}
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              {!ready ? (
                <ul className="grid gap-1">
                  {unfinished.map(({ section, titleKey }) => (
                    <li key={section}>
                      <Link
                        to={pathForStep(firstStepOf(section))}
                        className="flex items-center justify-between rounded-lg px-2 py-1.5 text-sm hover:bg-muted"
                      >
                        {finishKey(titleKey)}
                        <ArrowRight className="size-4 text-muted-foreground" aria-hidden />
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : null}
              <FieldLabel htmlFor="discoverable">
                <Field orientation="horizontal" data-disabled={!ready || undefined}>
                  <Switch
                    id="discoverable"
                    checked={discoverable}
                    onCheckedChange={setDiscoverable}
                    disabled={!ready}
                    className="data-checked:bg-success"
                  />
                  <FieldContent>
                    <FieldTitle>{trans("creatorSetup.review.ready.discoverable")}</FieldTitle>
                    <FieldDescription className="text-xs">
                      {trans("creatorSetup.review.ready.discoverableHint")}
                    </FieldDescription>
                  </FieldContent>
                </Field>
              </FieldLabel>
              {publish.error ? (
                <Alert variant="destructive">
                  <CircleAlert aria-hidden />
                  <AlertTitle>{publish.error.title}</AlertTitle>
                  <AlertDescription>{publish.error.message}</AlertDescription>
                </Alert>
              ) : null}
              <Button
                size="lg"
                className="w-full"
                disabled={!ready || publish.isLoading}
                onClick={onPublish}
              >
                {publish.isLoading ? <Spinner /> : <Rocket data-icon="inline-start" />}
                {publish.isLoading
                  ? trans("creatorSetup.review.publishing")
                  : wasPublished
                    ? trans("creatorSetup.review.saveChanges")
                    : trans("creatorSetup.review.publish")}
              </Button>
            </CardContent>
          </Card>
        }
      >
        <div className="grid gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="flex items-center gap-2 text-sm font-semibold">
              {trans("creatorSetup.review.brandsSee")}
              <Badge variant="outline">{trans("creatorSetup.review.preview")}</Badge>
            </p>
            <p className="text-xs text-muted-foreground">{trans("creatorSetup.review.exactly")}</p>
          </div>
          <CreatorCardPreview profile={profile} />
        </div>

        <Card className="[--card-spacing:--spacing(6)]">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-lg">
              <EyeOff className="size-4 text-muted-foreground" aria-hidden />
              {trans("creatorSetup.review.hiddenTitle")}
            </CardTitle>
            <CardDescription>{trans("creatorSetup.review.hiddenDescription")}</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            <ul className="grid gap-x-8 gap-y-2 md:grid-cols-2">
              {hidden.map((line) => (
                <li key={line} className="flex items-center gap-2 border-b py-2 text-sm">
                  <Lock className="size-3.5 text-muted-foreground" aria-hidden />
                  <span className="flex-1">{line}</span>
                  <Badge variant="secondary">{trans("creatorSetup.review.private")}</Badge>
                </li>
              ))}
            </ul>
            <p className="text-xs text-muted-foreground">
              {trans("creatorSetup.review.hiddenNote")}
            </p>
          </CardContent>
        </Card>

        <SetupFooter
          onBack={() => goToStep(CreatorSetupStep.Values)}
          saving={false}
          continueLabel={
            wasPublished
              ? trans("creatorSetup.review.saveChanges")
              : trans("creatorSetup.review.publish")
          }
          onContinue={onPublish}
          disabled={!ready || publish.isLoading}
          extra={
            !wasPublished ? (
              <span className="text-xs text-muted-foreground">
                {trans("creatorSetup.review.notVisible")}
              </span>
            ) : null
          }
        />
      </SetupColumns>
    </div>
  );
}

export { ReviewPage as Component };
