import { CircleCheck, Cpu, Scale, Users } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { RailCard } from "@/pages/dashboard/creator-setup/RailCard";
import { SetupRailColumns } from "@/components/setup/SetupRailColumns";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { DISCOVERY_PRESETS } from "@/features/campaigns/campaignFlow";
import { useCampaignFlow, useSaveCampaign } from "@/features/campaigns/useCampaignFlow";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStep, DiscoveryMode } from "@/services/Campaigns/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ShortlistPage.module.scss";

const DISCOVERY_MS = 20_000;

// D09 · Shape the shortlist. Pick a preset and fairness on/off, then publish to start discovery.
// Saving sends campaign_discovery_policy; competitor rules are set on D08.
export function ShortlistPage() {
  const { campaign, setCampaign, goToStep } = useCampaignFlow();
  const [mode, setMode] = useState<DiscoveryMode>(
    campaign?.discovery_policy?.mode ?? DiscoveryMode.Adjacent,
  );
  const [fairness, setFairness] = useState(
    campaign?.discovery_policy?.enable_fairness_rerank ?? true,
  );
  const body = (publish: boolean) => ({
    step: CampaignStep.Shortlist,
    discovery: { mode, enable_fairness_rerank: fairness },
    publish,
  });
  const publish = useSaveCampaign();
  const saveDraft = useSaveCampaign(() => toast.success(trans("campaign.shortlist.saved")));

  // While discovery runs, re-read the campaign until the ranked list is ready.
  const running = campaign?.discovery_running ?? false;
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!running || !campaign) return;
    const started = Date.now();
    const tick = window.setInterval(() => setElapsed(Date.now() - started), 250);
    const poll = window.setInterval(async () => {
      const { data } = await campaignService.get(new AbortController().signal, campaign.id);
      if (!data.discovery_running) setCampaign(data);
    }, 2000);
    return () => {
      window.clearInterval(tick);
      window.clearInterval(poll);
    };
  }, [running, campaign, setCampaign]);

  if (!campaign) return null;

  const published = Boolean(campaign.published_at);

  // A rough before/after for the fairness switch; the real numbers come with discovery.
  const newerShare = (on: boolean) =>
    `${Math.round((on ? 0.3 : 0.1) * 100 + (mode === DiscoveryMode.FreshToVertical ? 10 : 0))}%`;

  if (published) {
    const done = !running;
    return (
      <Card className={mergeClassProp(common.cardRoomy, styles.discovery)}>
        <CardHeader>
          <CardTitle className={common.cardTitleWithIcon}>
            {done ? <CircleCheck className={common.iconSuccess} aria-hidden /> : <Spinner />}
            {done
              ? trans("campaign.shortlist.discoveryDone")
              : trans("campaign.shortlist.discoveryTitle")}
          </CardTitle>
          <CardDescription>
            {done
              ? trans("campaign.shortlist.discoveryDoneBody")
              : trans("campaign.shortlist.discoveryBody")}
          </CardDescription>
        </CardHeader>
        <CardContent className={common.stack}>
          <Progress
            value={done ? 100 : Math.min(95, Math.round((elapsed / DISCOVERY_MS) * 100))}
            className={mergeClassProp(styles.discoveryBar, done && common.successBar)}
            aria-label={trans("campaign.shortlist.discoveryTitle")}
          />
          <p className={mergeClassProp(common.hint, common.row)}>
            <Cpu className={common.iconSmall} aria-hidden />
            {trans("campaign.shortlist.model")}
          </p>
          {done ? (
            <div className={common.rowWrap}>
              <Link
                to={paths.dashboard.campaignRecommendations(campaign.id)}
                className={buttonVariants()}
              >
                <Users data-icon="inline-start" />
                {trans("campaign.shortlist.viewRanked")}
              </Link>
              <Link
                to={paths.dashboard.campaigns}
                className={buttonVariants({ variant: "outline" })}
              >
                {trans("campaign.shortlist.viewCampaigns")}
              </Link>
            </div>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  return (
    <SetupRailColumns
      rail={
        <RailCard icon={Scale} title={trans("campaign.shortlist.fairnessTitle")}>
          <p className={mergeClassProp(common.hint, !fairness && styles.previewActive)}>
            {trans("campaign.shortlist.fairnessBefore", { share: newerShare(false) })}
          </p>
          <p className={mergeClassProp(common.hint, fairness && styles.previewActive)}>
            {trans("campaign.shortlist.fairnessAfter", { share: newerShare(true) })}
          </p>
          <p className={mergeClassProp(common.hint, common.row)}>
            <Cpu className={common.iconSmall} aria-hidden />
            {trans("campaign.shortlist.model")}
          </p>
        </RailCard>
      }
    >
      <Card className={common.cardRoomy}>
        <CardHeader>
          <CardTitle className={common.cardTitle}>
            {trans("campaign.shortlist.presetTitle")}
          </CardTitle>
          <CardDescription>{trans("campaign.shortlist.presetDescription")}</CardDescription>
        </CardHeader>
        <CardContent>
          <RadioGroup
            value={mode}
            onValueChange={(value) => setMode(value as DiscoveryMode)}
            className={styles.presets}
          >
            {DISCOVERY_PRESETS.map((preset) => (
              <Label
                key={preset.mode}
                htmlFor={`preset-${preset.mode}`}
                className={mergeClassProp(
                  styles.preset,
                  mode === preset.mode && styles.presetActive,
                )}
              >
                <RadioGroupItem id={`preset-${preset.mode}`} value={preset.mode} />
                <span className={common.textColumn}>
                  <span className={styles.presetTitle}>{trans(preset.titleKey)}</span>
                  <span className={common.hint}>{trans(preset.descriptionKey)}</span>
                </span>
              </Label>
            ))}
          </RadioGroup>
        </CardContent>
      </Card>

      <Card className={common.cardRoomy}>
        <CardContent className={styles.fairness}>
          <div className={common.textColumn}>
            <Label htmlFor="fairness" className={styles.fairnessTitle}>
              {trans("campaign.shortlist.fairnessTitle")}
            </Label>
            <p className={common.mutedText}>{trans("campaign.shortlist.fairnessDescription")}</p>
          </div>
          <Switch
            id="fairness"
            checked={fairness}
            onCheckedChange={setFairness}
            className={common.successSwitch}
          />
        </CardContent>
      </Card>

      <SetupFooter
        onBack={() => goToStep(CampaignStep.CheckBrief, campaign.id)}
        onContinue={() => void publish.execute(body(true))}
        continueLabel={trans("campaign.shortlist.publish")}
        saving={publish.isLoading}
        disabled={saveDraft.isLoading}
        error={publish.error ?? saveDraft.error}
        extra={
          <Button
            type="button"
            variant="outline"
            size="lg"
            disabled={publish.isLoading || saveDraft.isLoading}
            onClick={() => void saveDraft.execute(body(false))}
          >
            {saveDraft.isLoading ? <Spinner /> : null}
            {saveDraft.isLoading
              ? trans("brandSetup.actions.savingDraft")
              : trans("brandSetup.actions.saveDraft")}
          </Button>
        }
      />
    </SetupRailColumns>
  );
}

export { ShortlistPage as Component };
