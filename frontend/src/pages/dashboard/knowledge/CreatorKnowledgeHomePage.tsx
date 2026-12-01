import { Link, Navigate, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { isRagEnabled } from "@/features/knowledge/flags";
import { InitialsAvatar } from "@/features/matching/MatchParts";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import {
  type CampaignLink,
  type KnowledgeCampaign,
  knowledgeCampaignsService,
} from "@/services/Knowledge/knowledgeCampaignsService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CreatorKnowledgeHomePage.module.scss";

const LINK_BADGE: Record<CampaignLink, string | undefined> = {
  proposal: undefined,
  invitation: undefined,
  collaboration: common.badgeSuccess,
  match: undefined,
  review: common.badgeWarning,
  open: undefined,
};
const IN_PROGRESS: CampaignLink[] = ["proposal", "invitation", "collaboration"];

function docsText(item: KnowledgeCampaign) {
  const { ready, reading } = item.documents;
  if (ready === 1) return trans("creatorKnowledge.home.docsReadyOne");
  if (ready > 1) return trans("creatorKnowledge.home.docsReady", { count: ready });
  if (reading > 0) return trans("creatorKnowledge.home.docsReading", { count: reading });
  return trans("creatorKnowledge.home.noDocs");
}

function Row({ item }: { item: KnowledgeCampaign }) {
  const reason = !item.askable
    ? trans("creatorKnowledge.askHintReview")
    : item.documents.ready === 0
      ? trans("creatorKnowledge.askHintNoDocs")
      : null;
  return (
    <li className={styles.row}>
      <InitialsAvatar name={item.brand_name} square />
      <div className={styles.rowText}>
        <span className={styles.campaign}>{item.campaign_name}</span>
        <span className={common.mutedText}>
          {[
            item.brand_name,
            item.match_pct != null && trans("creatorKnowledge.home.matchPct", { percent: item.match_pct }),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </div>
      <Badge variant="secondary" className={LINK_BADGE[item.link]}>
        {trans(`creatorKnowledge.home.links.${item.link}`)}
      </Badge>
      <span className={styles.docs}>{docsText(item)}</span>
      {reason ? (
        <span className={styles.askCell}>
          <Button type="button" size="sm" variant="outline" disabled title={reason} aria-label={`${trans("creatorKnowledge.ask")} · ${reason}`}>
            {trans("creatorKnowledge.ask")}
          </Button>
        </span>
      ) : (
        <Link
          to={paths.dashboard.knowledgeCampaign(item.campaign_id)}
          className={mergeClassProp(buttonVariants({ size: "sm" }), styles.askCell)}
          aria-label={`${trans("creatorKnowledge.ask")} · ${item.campaign_name}`}
        >
          {trans("creatorKnowledge.ask")}
        </Link>
      )}
    </li>
  );
}

function Group({ title, items }: { title: string; items: KnowledgeCampaign[] }) {
  if (!items.length) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className={common.cardTitle}>
          <h2>
            {title} <span className={styles.count}>· {items.length}</span>
          </h2>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ul className={styles.rows}>
          {items.map((item) => (
            <Row key={item.campaign_id} item={item} />
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

// B15a · Creator knowledge home (DRAFT): every campaign the creator can ask about, by link.
export function CreatorKnowledgeHomePage() {
  const [params] = useSearchParams();
  const brandId = params.get("brand") ?? undefined;
  const list = useApi((signal) => knowledgeCampaignsService.list(signal, brandId), {
    immediate: isRagEnabled(),
  });

  if (!isRagEnabled()) return <Navigate to={paths.dashboard.home} replace />;
  if (list.error) return <ErrorScreen error={list.error} onRetry={() => void list.execute()} />;
  if (!list.data) return <PageLoader />;

  const items = list.data.items;
  const inProgress = items.filter((item) => IN_PROGRESS.includes(item.link));
  const matched = items.filter((item) => !IN_PROGRESS.includes(item.link));
  const brandName = brandId ? items[0]?.brand_name : undefined;

  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <div className={common.rowWrap}>
          <h1 className={common.pageTitle}>{trans("creatorKnowledge.home.title")}</h1>
          <Badge className={common.badgeWarning}>{trans("creatorKnowledge.home.draft")}</Badge>
        </div>
        <p className={common.mutedText}>{trans("creatorKnowledge.home.subtitle")}</p>
        {brandId && (
          <p className={common.hint}>
            {brandName && trans("creatorKnowledge.home.filteredBy", { brand: brandName })}{" "}
            <Link className={common.link} to={paths.dashboard.knowledge}>
              {trans("creatorKnowledge.home.showAll")}
            </Link>
          </p>
        )}
      </header>
      <div className={styles.columns}>
        <div className={styles.main}>
          {items.length === 0 ? (
            <Card>
              <CardContent className={styles.empty}>
                <p className={common.mutedText}>{trans("creatorKnowledge.home.empty")}</p>
                <Link to={paths.dashboard.opportunities} className={buttonVariants({ size: "sm" })}>
                  {trans("creatorKnowledge.home.openOpportunities")}
                </Link>
              </CardContent>
            </Card>
          ) : (
            <>
              <Group title={trans("creatorKnowledge.home.groups.applied")} items={inProgress} />
              <Group title={trans("creatorKnowledge.home.groups.matched")} items={matched} />
            </>
          )}
        </div>
        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                <h2>{trans("creatorKnowledge.home.whereTitle")}</h2>
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className={styles.sideText}>{trans("creatorKnowledge.home.whereBody")}</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                <h2>{trans("creatorKnowledge.home.whyTitle")}</h2>
              </CardTitle>
            </CardHeader>
            <CardContent>
              <dl className={styles.why}>
                {(["proposal", "invitation", "collaboration", "match", "review"] as const).map((link) => (
                  <div key={link}>
                    <dt>
                      <Badge variant="secondary" className={LINK_BADGE[link]}>
                        {trans(`creatorKnowledge.home.links.${link}`)}
                      </Badge>
                    </dt>
                    <dd>{trans(`creatorKnowledge.home.why.${link}`)}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
          <p className={common.hint}>{trans("creatorKnowledge.home.privacy")}</p>
        </aside>
      </div>
    </div>
  );
}

export { CreatorKnowledgeHomePage as Component };
