import { BarChart3, FileSearch, Handshake, Pencil, Sparkles, UserRoundX } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  campaignAction,
  campaignWindow,
  statusClass,
  statusLabel,
} from "@/features/campaigns/campaignDisplay";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CampaignDetailPage.module.scss";

// One campaign: what it asks for, and the doors into discovery (E01, E03) and editing.
export function CampaignDetailPage() {
  const { id = "" } = useParams();
  const campaign = useApi((signal) => campaignService.get(signal, id), { immediate: true });

  if (campaign.error)
    return <ErrorScreen error={campaign.error} onRetry={() => void campaign.execute()} />;
  if (!campaign.data) return <PageLoader />;
  const c = campaign.data;
  const r = c.requirements;
  const published = Boolean(c.published_at);

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <span className={common.pageEyebrow}>{trans("campaign.detail.eyebrow")}</span>
          <h1 className={common.pageTitle}>{c.title}</h1>
          <p className={common.pageDescription}>
            <Badge className={mergeClassProp(statusClass(c.status))}>{statusLabel(c.status)}</Badge>{" "}
            {campaignWindow(c)}
          </p>
        </div>
        <div className={common.rowWrap}>
          {!published ? (
            <Link
              to={campaignAction(c).path}
              className={buttonVariants({ variant: "outline", size: "lg" })}
            >
              <Pencil data-icon="inline-start" />
              {trans("campaign.detail.continue")}
            </Link>
          ) : null}
          {published ? (
            <>
              <Link
                to={paths.dashboard.collaborationsFor(id)}
                className={buttonVariants({ variant: "outline", size: "lg" })}
              >
                <Handshake data-icon="inline-start" />
                {trans("campaign.detail.board")}
              </Link>
              <Link
                to={paths.dashboard.campaignResults(id)}
                className={buttonVariants({ variant: "outline", size: "lg" })}
              >
                <BarChart3 data-icon="inline-start" />
                {trans("campaign.detail.results")}
              </Link>
            </>
          ) : null}
          <Link
            to={paths.dashboard.campaignExclusions(id)}
            className={buttonVariants({ variant: "outline", size: "lg" })}
          >
            <UserRoundX data-icon="inline-start" />
            {trans("campaign.detail.leftOut")}
          </Link>
          <Link
            to={paths.dashboard.campaignRecommendations(id)}
            className={buttonVariants({ size: "lg" })}
          >
            <Sparkles data-icon="inline-start" />
            {trans("campaign.detail.recommendations")}
          </Link>
        </div>
      </header>

      <div className={styles.columns}>
        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>
              {trans("campaign.detail.requirementsTitle")}
            </CardTitle>
            <CardDescription>{trans("campaign.detail.requirementsBody")}</CardDescription>
          </CardHeader>
          <CardContent>
            <dl className={styles.facts}>
              <Fact label={trans("campaign.detail.objective")} value={c.objective ?? "—"} />
              <Fact label={trans("campaign.detail.category")} value={r.category ?? "—"} />
              <Fact
                label={trans("campaign.detail.platforms")}
                value={r.platforms.join(", ") || "—"}
              />
              <Fact
                label={trans("campaign.detail.deliverables")}
                value={r.content_types.join(", ") || "—"}
              />
              <Fact
                label={trans("campaign.detail.languages")}
                value={r.languages.join(", ") || "—"}
              />
              <Fact
                label={trans("campaign.detail.geographies")}
                value={r.geographies.join(", ") || "—"}
              />
              <Fact
                label={trans("campaign.detail.budget")}
                value={c.budget_max ? formatCurrency(c.budget_max) : "—"}
              />
              <Fact
                label={trans("campaign.detail.maxRate")}
                value={r.max_rate_inr ? formatCurrency(r.max_rate_inr) : "—"}
              />
            </dl>
          </CardContent>
        </Card>

        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitleWithIcon}>
              <FileSearch className={common.iconMuted} aria-hidden />
              {trans("campaign.detail.briefTitle")}
            </CardTitle>
            <CardDescription>{trans("campaign.detail.briefBody")}</CardDescription>
          </CardHeader>
          <CardContent>
            <p className={styles.brief}>{c.raw_brief}</p>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className={styles.fact}>
      <dt className={common.eyebrow}>{label}</dt>
      <dd className={styles.factValue}>{value}</dd>
    </div>
  );
}

export { CampaignDetailPage as Component };
