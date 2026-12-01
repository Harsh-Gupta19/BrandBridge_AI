import { Copy, Lock, MoreHorizontal, Pencil, Users } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PagePlaceholder } from "@/components/PagePlaceholder";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuthStore } from "@/features/auth/authStore";
import { campaignAbilities, useCampaignActions } from "@/features/campaigns/CampaignActions";
import {
  campaignAction,
  campaignWindow,
  CLOSED_STATUSES,
  DRAFT_STATUSES,
  LIVE_STATUSES,
  statusClass,
  statusLabel,
} from "@/features/campaigns/campaignDisplay";
import { deliverableLabel, pathForCampaignStep } from "@/features/campaigns/campaignFlow";
import { languageLabel, platformName } from "@/features/creators/setup/catalog";
import { AskAboutRulesButton } from "@/features/knowledgeCampaigns/AskAboutRulesButton";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { modelName } from "@/features/matching/format";
import { categoryName } from "@/features/taxonomy/categories";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { type Campaign, CampaignStatus, CampaignStep, type CampaignSummary } from "@/services/Campaigns/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "./discovery/Breadcrumb";
import styles from "./CampaignDetailPage.module.scss";

const money = (value: number | null | undefined, currency = "INR") =>
  value == null ? null : formatCurrency(value, currency);
const none = () => trans("campaign.detail.none");

/** One "label · value" row of a card; left out when there is no value. */
function Fact({ label, value }: { label: string; value: ReactNode }) {
  if (value == null || value === "") return null;
  return (
    <div className={styles.fact}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

/** Matched, invited, signed and budget used: the same counts as the D06 row. */
function Numbers({ summary, campaign }: { summary: CampaignSummary | undefined; campaign: Campaign }) {
  const budget = campaign.budget_max;
  const used = summary?.committed_spend_inr ?? 0;
  const counts = [
    { label: trans("campaign.list.columns.matched"), value: summary?.matched },
    { label: trans("campaign.list.columns.invited"), value: summary?.invited },
    { label: trans("campaign.list.columns.signed"), value: summary?.signed },
  ];
  return (
    <Card className={styles.numbers}>
      {counts.map((item) => (
        <div key={item.label} className={styles.number}>
          <span className={styles.numberValue}>{item.value ?? "—"}</span>
          <span className={styles.numberLabel}>{item.label}</span>
        </div>
      ))}
      <div className={mergeClassProp(styles.number, styles.numberWide)}>
        <span className={styles.numberValue}>{used ? money(used, campaign.currency) : none()}</span>
        <span className={styles.numberLabel}>
          {budget != null
            ? trans("campaign.detail.usedOf", { total: money(budget, campaign.currency) ?? "" })
            : trans("campaign.list.columns.budgetUsed")}
        </span>
        {budget ? (
          <span className={styles.bar} aria-hidden>
            <span style={{ width: `${Math.min(100, (used / budget) * 100)}%` }} />
          </span>
        ) : null}
      </div>
    </Card>
  );
}

/** The brand's page for one campaign: what it asks, where it stands, and what to do next. */
function BrandCampaign({ id }: { id: string }) {
  const one = useApi(campaignService.get);
  const list = useApi(campaignService.listMine);
  const { execute: load } = one;
  const { execute: loadList } = list;
  useEffect(() => {
    void load(id);
    void loadList();
  }, [id, load, loadList]);

  const campaign = one.data;
  const summary = list.data?.find((row) => row.id === id);
  const actions = useCampaignActions(campaign ?? null, () => {
    void load(id);
    void loadList();
  });

  if (one.error) {
    return (
      <div className={styles.root}>
        <Breadcrumb items={[{ label: trans("campaign.list.title"), to: paths.dashboard.campaigns }]} />
        <ErrorScreen
          error={one.error}
          title={trans("campaign.detail.notFoundTitle")}
          onRetry={() => void load(id)}
        />
      </div>
    );
  }
  if (!campaign) {
    return (
      <div className={styles.root} aria-busy="true">
        <Skeleton className={styles.skeletonTitle} />
        <Skeleton className={styles.skeletonBlock} />
      </div>
    );
  }

  const r = campaign.requirements;
  const live = LIVE_STATUSES.includes(campaign.status);
  const draft = DRAFT_STATUSES.includes(campaign.status);
  const ended = CLOSED_STATUSES.includes(campaign.status);
  const can = campaignAbilities(campaign.status);
  const matching = isMatchingV2Enabled();
  const next = campaignAction({ id: campaign.id, status: campaign.status, step: campaign.step });
  const dates = campaignWindow(campaign);
  const preset = campaign.discovery_policy?.mode;
  const list_ = (values: string[]) => (values.length ? values.join(", ") : null);
  const age =
    r.target_age_min != null || r.target_age_max != null
      ? trans("campaign.detail.ages", { from: r.target_age_min ?? "—", to: r.target_age_max ?? "—" })
      : null;
  const budget =
    campaign.budget_max != null
      ? [money(campaign.budget_min, campaign.currency), money(campaign.budget_max, campaign.currency)]
          .filter(Boolean)
          .join(" – ")
      : null;

  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[{ label: trans("campaign.list.title"), to: paths.dashboard.campaigns }, { label: campaign.title }]}
          />
          <h1 className={mergeClassProp(common.pageTitle, styles.titleLine)}>
            {campaign.title}
            <Badge variant="outline" className={statusClass(campaign.status)}>
              {statusLabel(campaign.status)}
            </Badge>
          </h1>
          <p className={common.pageDescription}>
            {[
              summary?.product_name ?? trans("campaign.detail.wholeBrand"),
              dates,
              campaign.objective ? trans(`campaign.objectives.${campaign.objective}`) : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className={common.rowWrap}>
          {draft ? (
            <Link
              to={pathForCampaignStep(CampaignStep.Describe, campaign.id)}
              className={buttonVariants({ variant: "outline" })}
            >
              <Pencil data-icon="inline-start" />
              {trans("campaign.detail.editBrief")}
            </Link>
          ) : null}
          {live && matching ? (
            <Link to={paths.dashboard.campaignRecommendations(campaign.id)} className={buttonVariants()}>
              <Users data-icon="inline-start" />
              {trans("campaign.detail.rankedCreators")}
            </Link>
          ) : ended ? (
            <Link to={paths.dashboard.campaignResults(campaign.id)} className={buttonVariants()}>
              {trans("campaign.list.results")}
            </Link>
          ) : draft ? (
            <Link to={next.path} className={buttonVariants()}>
              {next.label}
            </Link>
          ) : null}
          <DropdownMenu>
            <DropdownMenuTrigger
              className={buttonVariants({ variant: "outline", size: "icon" })}
              aria-label={trans("campaign.list.menu", { title: campaign.title })}
              disabled={actions.busy}
            >
              <MoreHorizontal />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={actions.duplicate}>
                <Copy />
                {trans("campaign.list.duplicate")}
              </DropdownMenuItem>
              {can.close || can.archive ? <DropdownMenuSeparator /> : null}
              {can.close ? (
                <DropdownMenuItem variant="destructive" onSelect={actions.askClose}>
                  {trans("campaign.list.close")}
                </DropdownMenuItem>
              ) : null}
              {can.archive ? (
                <DropdownMenuItem onSelect={actions.askArchive}>{trans("campaign.list.archive")}</DropdownMenuItem>
              ) : null}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>

      {draft ? null : <Numbers summary={summary} campaign={campaign} />}

      <div className={styles.columns}>
        <div className={styles.main}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle>{trans("campaign.check.mustTitle")}</CardTitle>
              <CardDescription>{trans("campaign.check.mustBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              <dl className={styles.facts}>
                <Fact
                  label={trans("campaign.check.fields.deliverables")}
                  value={list_(
                    (r.deliverables ?? []).map((l) =>
                      trans("campaign.detail.deliverableCount", { count: l.count, type: deliverableLabel(l.content_type) }),
                    ),
                  )}
                />
                <Fact label={trans("campaign.check.fields.platforms")} value={list_(r.platforms.map(platformName))} />
                <Fact label={trans("campaign.check.fields.geographies")} value={list_(r.geographies)} />
                <Fact label={trans("campaign.check.fields.languages")} value={list_(r.languages.map(languageLabel))} />
                <Fact label={trans("campaign.check.fields.audience_age")} value={age} />
                <Fact
                  label={trans("campaign.check.fields.min_followers")}
                  value={r.min_followers != null ? r.min_followers.toLocaleString("en-IN") : null}
                />
                {/* The cap is always in rupees; no cap is said, not left out (D08 and E01 say it too). */}
                <Fact
                  label={trans("campaign.check.fields.max_rate")}
                  value={money(r.max_rate_inr) ?? trans("campaign.check.noCap")}
                />
                <Fact
                  label={trans("campaign.check.fields.categories")}
                  value={list_(r.preferred_categories.map(categoryName))}
                />
              </dl>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle>{trans("campaign.check.prefsTitle")}</CardTitle>
              <CardDescription>{trans("campaign.check.prefsBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              <dl className={styles.facts}>
                <Fact label={trans("campaign.check.fields.budget")} value={budget} />
                <Fact label={trans("campaign.check.fields.dates")} value={dates || null} />
                <Fact
                  label={trans("campaign.detail.deal")}
                  value={r.collaboration_model ? modelName(r.collaboration_model) : null}
                />
                <Fact
                  label={trans("campaign.check.fields.exclusivity")}
                  value={
                    r.exclusivity_days
                      ? trans("campaign.detail.exclusivity", {
                          days: r.exclusivity_days,
                          scope: r.exclusivity_scope ?? trans("campaign.detail.anyCompetitor"),
                        })
                      : null
                  }
                />
                <Fact
                  label={trans("campaign.check.fields.rules")}
                  value={
                    r.mandatory_constraints.length ? (
                      <ul className={styles.rules}>
                        {r.mandatory_constraints.map((rule) => (
                          <li key={rule}>{rule}</li>
                        ))}
                      </ul>
                    ) : null
                  }
                />
                <Fact
                  label={trans("campaign.check.fields.competitors")}
                  value={
                    campaign.competitor_policies.length ? (
                      <ul className={styles.rules}>
                        {campaign.competitor_policies.map((p) => (
                          <li key={p.competitor.id}>
                            {trans("campaign.detail.competitorRule", {
                              action: trans(`campaign.competitors.action.${p.action}`),
                              brand: p.competitor.brand,
                              did: trans(`campaign.competitors.association.${p.association_type}`),
                              days: p.lookback_days,
                            })}
                          </li>
                        ))}
                      </ul>
                    ) : null
                  }
                />
                <Fact
                  label={trans("campaign.check.discoverable")}
                  value={trans(campaign.is_discoverable ? "campaign.check.yes" : "campaign.check.no")}
                />
              </dl>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle>{trans("campaign.check.briefTitle")}</CardTitle>
              <CardDescription>{trans("campaign.check.wordForWord")}</CardDescription>
            </CardHeader>
            <CardContent>
              <p className={styles.brief}>{campaign.raw_brief || none()}</p>
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={styles.sideTitle}>
                {live || ended ? <Lock className={common.iconSmall} aria-hidden /> : null}
                {trans(live || ended ? "campaign.detail.lockedTitle" : "campaign.detail.draftTitle")}
              </CardTitle>
              <CardDescription>
                {trans(
                  live
                    ? "campaign.detail.lockedLive"
                    : ended
                      ? "campaign.detail.lockedEnded"
                      : campaign.status === CampaignStatus.Ready
                        ? "campaign.detail.draftReady"
                        : "campaign.detail.draftBody",
                )}
              </CardDescription>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {live || ended ? (
                <Button type="button" variant="outline" onClick={actions.duplicate} disabled={actions.busy}>
                  <Copy data-icon="inline-start" />
                  {trans(live ? "campaign.detail.duplicateToChange" : "campaign.detail.duplicateAsNew")}
                </Button>
              ) : (
                <Link to={next.path} className={buttonVariants({ variant: "outline" })}>
                  {next.label}
                </Link>
              )}
              {campaign.confirmed_at ? (
                <span className={common.hint}>
                  {trans("campaign.detail.confirmedOn", {
                    when: new Date(campaign.confirmed_at).toLocaleDateString("en-IN", {
                      day: "numeric",
                      month: "short",
                      year: "numeric",
                    }),
                  })}
                </span>
              ) : null}
            </CardContent>
          </Card>

          {campaign.confirmed_at ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={styles.sideTitle}>{trans("campaign.detail.shortlistTitle")}</CardTitle>
                <CardDescription>
                  {trans("campaign.detail.shortlistLine", {
                    preset: preset ? trans(`campaign.presets.${preset}.title`) : trans("campaign.check.notSet"),
                    fairness: trans(
                      campaign.discovery_policy?.enable_fairness_rerank
                        ? "campaign.detail.fairnessOn"
                        : "campaign.detail.fairnessOff",
                    ),
                  })}
                </CardDescription>
              </CardHeader>
              {ended ? null : (
                <CardContent>
                  <Link to={pathForCampaignStep(CampaignStep.Shortlist, campaign.id)} className={common.link}>
                    {trans("campaign.detail.changeShortlist")}
                  </Link>
                </CardContent>
              )}
            </Card>
          ) : null}

          {draft ? null : (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={styles.sideTitle}>{trans("campaign.detail.jumpTitle")}</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className={styles.jumps}>
                  {matching && live ? (
                    <>
                      <li>
                        <Link to={paths.dashboard.campaignRecommendations(campaign.id)} className={common.link}>
                          {trans("campaign.detail.rankedCreators")}
                        </Link>
                      </li>
                      <li>
                        <Link to={paths.dashboard.campaignExclusions(campaign.id)} className={common.link}>
                          {trans("matching.exclusions.title")}
                        </Link>
                      </li>
                    </>
                  ) : null}
                  <li>
                    <Link to={paths.dashboard.proposalsFor(campaign.id)} className={common.link}>
                      {trans("campaign.detail.proposals")}
                    </Link>
                  </li>
                  <li>
                    <Link to={paths.dashboard.collaborationsFor(campaign.id)} className={common.link}>
                      {trans("campaign.detail.collaborations")}
                    </Link>
                  </li>
                  {ended ? (
                    <li>
                      <Link to={paths.dashboard.campaignResults(campaign.id)} className={common.link}>
                        {trans("campaign.list.results")}
                      </Link>
                    </li>
                  ) : null}
                </ul>
              </CardContent>
            </Card>
          )}
        </aside>
      </div>
      {actions.dialog}
    </div>
  );
}

export function CampaignDetailPage() {
  const { id } = useParams();
  const activeRole = useAuthStore((state) => state.activeRole);
  const user = useAuthStore((state) => state.user);
  const asCreator = (activeRole ?? user?.roles[0]) === "CREATOR";

  if (!asCreator && id) return <BrandCampaign id={id} />;

  // A creator sees a campaign on B12 (as matched to them); here they can ask about its rules.
  return (
    <div className={styles.root}>
      <PagePlaceholder
        title={trans("pages.campaignDetail.title", { id: id ?? "" }).trim()}
        description={trans("pages.campaignDetail.description")}
      />
      {/* Creators ask about this campaign's rules on B15 only (D4); behind VITE_RAG_ENABLED. */}
      {id && <AskAboutRulesButton campaignId={id} className={styles.askPanel} />}
    </div>
  );
}

export { CampaignDetailPage as Component };
