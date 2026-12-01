import { FileText, Lock } from "lucide-react";
import { Link, Navigate, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { isRagEnabled, isSample } from "@/features/knowledge/flags";
import { SampleBadge } from "@/features/knowledge/SampleGuideline";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import {
  type CampaignDocument,
  type KnowledgeCampaign,
  knowledgeCampaignsService,
} from "@/services/Knowledge/knowledgeCampaignsService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { KnowledgeChat } from "./KnowledgeChat";

import styles from "./CreatorAskPage.module.scss";

const DOCUMENT_TYPES = ["PRODUCT_SHEET", "GUIDELINE", "OTHER"] as const;
type DocumentType = (typeof DOCUMENT_TYPES)[number];
const typeOf = (value: string): DocumentType =>
  (DOCUMENT_TYPES as readonly string[]).includes(value) ? (value as DocumentType) : "OTHER";

// One row of "What's searchable here": name, type and size, product, and its reading status.
function DocumentRow({ document }: { document: CampaignDocument }) {
  const size =
    document.page_count == null
      ? null
      : document.page_count === 1
        ? trans("creatorKnowledge.page.documentPagesOne", { sections: document.sections })
        : trans("creatorKnowledge.page.documentPages", {
            pages: document.page_count,
            sections: document.sections,
          });
  // A sample guideline's file name is an internal id: show its title ("… (AI-written)").
  const name = isSample(document) ? document.title : document.filename;
  return (
    <li className={styles.document}>
      <FileText aria-hidden className={mergeClassProp(common.icon, common.iconMuted)} />
      <div className={styles.documentText}>
        <p className={styles.documentName} title={name}>
          {name} <SampleBadge item={document} />
        </p>
        <p className={styles.documentMeta}>
          {[trans(`creatorKnowledge.page.documentTypes.${typeOf(document.document_type)}`), size]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {document.product_name && (
          <p className={styles.documentMeta}>
            {trans("creatorKnowledge.page.documentProduct", { product: document.product_name })}
          </p>
        )}
      </div>
      <Badge
        variant={document.status === "ready" ? "secondary" : "outline"}
        className={mergeClassProp(
          styles.documentStatus,
          document.status === "ready" && common.badgeSuccess,
          document.status === "failed" && common.badgeDestructive,
        )}
      >
        {trans(`creatorKnowledge.page.documentStatus.${document.status}`)}
      </Badge>
    </li>
  );
}

function Crumbs({ item }: { item?: KnowledgeCampaign }) {
  return (
    <nav aria-label={trans("creatorKnowledge.page.breadcrumbLabel")} className={styles.crumbs}>
      <Link to={paths.dashboard.knowledge} className={common.link}>
        {trans("creatorKnowledge.page.crumb")}
      </Link>
      {item && (
        <>
          <span aria-hidden>›</span>
          <Link to={paths.dashboard.knowledgeForBrand(item.brand_id)} className={common.link}>
            {item.brand_name}
          </Link>
          <span aria-hidden>›</span>
          <span aria-current="page">{item.campaign_name}</span>
        </>
      )}
    </nav>
  );
}

// A friendly state instead of the ask box (not linked, Review only, nothing shared yet).
function StateCard({ title, body, action }: { title: string; body: string; action?: boolean }) {
  return (
    <Card className={styles.state}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <Lock aria-hidden className={common.iconMuted} />
          <h2>{title}</h2>
        </CardTitle>
        <CardDescription>{body}</CardDescription>
      </CardHeader>
      {action && (
        <CardContent>
          <Link to={paths.dashboard.opportunities} className={buttonVariants({ size: "sm" })}>
            {trans("creatorKnowledge.home.openOpportunities")}
          </Link>
        </CardContent>
      )}
    </Card>
  );
}

// B15 · Ask about one campaign's rules: a chat over the brand's shared documents (KnowledgeChat,
// same POST /knowledge/ask as the knowledge AskPanel) and the documents it searches.
export function CreatorAskPage() {
  const { campaignId = "" } = useParams();
  const { navigateTo } = useAppNavigate();
  const campaign = useApi((signal) => knowledgeCampaignsService.get(signal, campaignId), {
    immediate: isRagEnabled() && Boolean(campaignId),
  });
  const all = useApi((signal) => knowledgeCampaignsService.list(signal), { immediate: isRagEnabled() });

  if (!isRagEnabled()) return <Navigate to={paths.dashboard.home} replace />;
  const notLinked = campaign.errorResponse?.status === 404;
  if (campaign.error && !notLinked) {
    return <ErrorScreen error={campaign.error} onRetry={() => void campaign.execute()} />;
  }
  if (!campaign.data && !notLinked) return <PageLoader />;

  if (notLinked || !campaign.data) {
    return (
      <div className={styles.root}>
        <Crumbs />
        <StateCard
          title={trans("creatorKnowledge.page.notLinkedTitle")}
          body={trans("creatorKnowledge.page.notLinkedBody")}
          action
        />
      </div>
    );
  }

  const item = campaign.data;
  const picker = (all.data?.items ?? []).filter((c) => c.askable);
  // An open campaign (not applied to) isn't in the creator's own list: keep it selectable.
  if (!picker.some((c) => c.campaign_id === item.campaign_id)) picker.push(item);
  const blocked = !item.askable
    ? { title: trans("creatorKnowledge.page.reviewTitle"), body: trans("creatorKnowledge.page.reviewBody") }
    : item.documents.ready === 0
      ? {
          title: trans("creatorKnowledge.page.noDocsTitle"),
          body: trans("creatorKnowledge.page.noDocsBody", { brand: item.brand_name }),
        }
      : null;

  return (
    <div className={styles.root}>
      <Crumbs item={item} />
      <header className={styles.header}>
        <div className={styles.titleBlock}>
          <h1 className={common.pageTitle}>{trans("creatorKnowledge.page.title", { campaign: item.campaign_name })}</h1>
          <p className={common.mutedText}>{trans("creatorKnowledge.page.subtitle", { brand: item.brand_name })}</p>
        </div>
        {picker.length > 1 && (
          <Select
            value={item.campaign_id}
            onValueChange={(next) => navigateTo(paths.dashboard.knowledgeCampaign(next))}
          >
            <SelectTrigger className={styles.picker} aria-label={trans("creatorKnowledge.page.switchLabel")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {picker.map((c) => (
                <SelectItem key={c.campaign_id} value={c.campaign_id}>
                  {c.campaign_name} · {c.brand_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </header>

      <div className={styles.columns}>
        <div className={styles.main}>
          {blocked ? (
            <StateCard title={blocked.title} body={blocked.body} />
          ) : (
            // key: a fresh thread for each campaign.
            <KnowledgeChat key={item.campaign_id} campaignId={item.campaign_id} brandName={item.brand_name} />
          )}
        </div>
        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                <h2>{trans("creatorKnowledge.page.searchableTitle")}</h2>
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {item.shared_documents?.length ? (
                <ul className={styles.documents}>
                  {item.shared_documents.map((document) => (
                    <DocumentRow key={document.id} document={document} />
                  ))}
                </ul>
              ) : (
                <p>{trans("creatorKnowledge.page.searchable", item.documents)}</p>
              )}
              <p className={common.hint}>{trans("creatorKnowledge.page.searchableNote", { brand: item.brand_name })}</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                <h2>{trans("creatorKnowledge.page.dontKnowTitle")}</h2>
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className={styles.sideText}>{trans("creatorKnowledge.page.dontKnowBody")}</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                <h2>{trans("creatorKnowledge.page.whyTitle")}</h2>
              </CardTitle>
            </CardHeader>
            <CardContent className={common.rowWrap}>
              <Badge variant="secondary">{trans(`creatorKnowledge.home.links.${item.link}`)}</Badge>
              <span className={styles.sideText}>{trans(`creatorKnowledge.home.why.${item.link}`)}</span>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

export { CreatorAskPage as Component };
