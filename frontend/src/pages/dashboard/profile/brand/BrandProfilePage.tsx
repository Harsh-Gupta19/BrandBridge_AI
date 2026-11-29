import { ArrowRight, Check, Circle, Eye, Info, Pencil } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import {
  BRAND_SECTIONS,
  brandCompletenessScore,
  brandSectionStatus,
  pathForBrandStep,
  resumeBrandStep,
} from "@/features/brands/setup/brandSetupFlow";
import { audienceText, platformName } from "@/features/creators/setup/catalog";
import { formatDate, formatDateTime, initials } from "@/features/creators/setup/format";
import { isRagEnabled } from "@/features/knowledge/flags";
import { categoryName } from "@/features/taxonomy/categories";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import {
  type BrandProfile,
  BrandProfileStatus,
  BrandProductStatus,
  DocumentIngestStatus,
  SectionStatus,
} from "@/services/Brands/types";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus } from "@/services/Campaigns/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./BrandProfilePage.module.scss";

// A card title with its Edit link.
function CardHead({ title, action }: { title: string; action?: ReactNode }) {
  return (
    <CardHeader className={styles.cardHead}>
      <CardTitle className={common.cardTitle}>
        <h2>{title}</h2>
      </CardTitle>
      {action}
    </CardHeader>
  );
}

function EditLink({ to, label }: { to: string; label: string }) {
  return (
    <Link to={to} className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.edit)}>
      <Pencil aria-hidden />
      {label}
    </Link>
  );
}

// "COMPANY  Aurum Foods Pvt Ltd".
function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={styles.row}>
      <dt>{label}</dt>
      <dd>{children || <span className={common.mutedText}>{trans("myProfile.notAdded")}</span>}</dd>
    </div>
  );
}

function windowText(starts: string | null, ends: string | null) {
  if (!starts && !ends) return trans("myProfile.brand.openWindow");
  return `${formatDate(starts)} – ${formatDate(ends)}`;
}

function Profile({ profile }: { profile: BrandProfile }) {
  const campaigns = useApi(
    (signal) => campaignService.listMine(signal, CampaignStatus.Published),
    { immediate: true },
  );
  const published = profile.status === BrandProfileStatus.Published;
  const score = brandCompletenessScore(profile);
  const threshold = profile.completeness.publish_threshold;
  const setup = paths.dashboard.brandSetup;
  const products = profile.products.filter((product) => product.status === BrandProductStatus.Active);
  const docs = profile.documents;
  const count = (...statuses: DocumentIngestStatus[]) =>
    docs.filter((doc) => statuses.includes(doc.ingest_status)).length;
  const subtitle = [
    profile.industry,
    profile.city,
    profile.website_url?.replace(/^https?:\/\//, ""),
    trans("myProfile.brand.lastEdited", { date: formatDateTime(profile.updated_at) }),
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <>
      <header className={styles.header}>
        <div className={styles.identity}>
          <Avatar className={styles.logo}>
            {profile.logo_uri && <AvatarImage src={profile.logo_uri} alt="" />}
            <AvatarFallback className={styles.logoFallback}>{initials(profile.brand_name)}</AvatarFallback>
          </Avatar>
          <div className={styles.titleBlock}>
            <p className={common.eyebrow}>{trans("myProfile.brand.eyebrow")}</p>
            <div className={common.rowWrap}>
              <h1 className={common.pageTitle}>{profile.brand_name}</h1>
              <Badge variant="secondary" className={published ? common.badgeSuccess : undefined}>
                {trans(published ? "home.status.published" : "home.status.inProgress")}
              </Badge>
            </div>
            <p className={common.mutedText}>{subtitle}</p>
          </div>
        </div>
        {/* B16 as creators see it; only a published brand has a public page. */}
        {published && (
          <Link
            to={paths.dashboard.brandPublic(profile.id)}
            className={buttonVariants({ variant: "outline" })}
          >
            <Eye aria-hidden />
            {trans("myProfile.brand.previewAsCreator")}
          </Link>
        )}
      </header>

      <div className={styles.columns}>
        <div className={styles.main}>
          <Card>
            <CardHead
              title={trans("myProfile.brand.aboutTitle")}
              action={<EditLink to={setup.company} label={trans("myProfile.brand.editCompany")} />}
            />
            <CardContent className={common.stackSmall}>
              <dl className={styles.rows}>
                <Row label={trans("myProfile.brand.company")}>{profile.brand_name}</Row>
                <Row label={trans("myProfile.brand.industry")}>
                  {[profile.industry, profile.vertical && categoryName(profile.vertical)]
                    .filter(Boolean)
                    .join(" · ")}
                </Row>
                <Row label={trans("myProfile.brand.basedIn")}>{profile.city}</Row>
                <Row label={trans("myProfile.brand.website")}>
                  {profile.website_url && (
                    <span className={common.rowWrap}>
                      {profile.website_url.replace(/^https?:\/\//, "")}
                      {profile.website_verified_at && (
                        <Badge className={common.badgeSuccess}>{trans("myProfile.brand.verifiedDomain")}</Badge>
                      )}
                    </span>
                  )}
                </Row>
              </dl>
              {profile.description && <p className={styles.description}>{profile.description}</p>}
            </CardContent>
          </Card>

          <Card>
            <CardHead
              title={trans("myProfile.brand.productsTitle")}
              action={<EditLink to={setup.products} label={trans("myProfile.brand.editProducts")} />}
            />
            <CardContent>
              {products.length ? (
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>{trans("myProfile.brand.product")}</th>
                      <th>{trans("myProfile.brand.category")}</th>
                      <th>{trans("myProfile.brand.price")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {products.map((product) => (
                      <tr key={product.id}>
                        <td className={styles.strong}>{product.name}</td>
                        <td>{product.category ? categoryName(product.category) : "—"}</td>
                        <td>{product.price_inr != null ? formatCurrency(product.price_inr) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className={common.mutedText}>{trans("myProfile.brand.noProducts")}</p>
              )}
              <p className={common.hint}>{trans("myProfile.brand.retiredHidden")}</p>
            </CardContent>
          </Card>

          <Card>
            <CardHead title={trans("myProfile.brand.campaignsTitle")} />
            <CardContent className={common.stackSmall}>
              {campaigns.error ? (
                <ErrorScreen error={campaigns.error} onRetry={() => void campaigns.execute()} />
              ) : campaigns.data?.length ? (
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>{trans("myProfile.brand.campaign")}</th>
                      <th>{trans("myProfile.brand.window")}</th>
                      <th>{trans("myProfile.brand.creators")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {campaigns.data.map((campaign) => (
                      <tr key={campaign.id}>
                        <td className={styles.strong}>
                          <Link className={common.link} to={paths.dashboard.campaignDetail(campaign.id)}>
                            {campaign.title}
                          </Link>
                        </td>
                        <td>{windowText(campaign.starts_on, campaign.ends_on)}</td>
                        <td>
                          {trans("myProfile.brand.matchedInvited", {
                            matched: campaign.matched,
                            invited: campaign.invited,
                          })}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                !campaigns.isLoading && <p className={common.mutedText}>{trans("myProfile.brand.noCampaigns")}</p>
              )}
              <Link
                to={paths.dashboard.campaigns}
                className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.edit)}
              >
                {trans("myProfile.brand.openCampaigns")}
                <ArrowRight data-icon="inline-end" />
              </Link>
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHead title={trans("myProfile.brand.howTitle")} />
            <CardContent className={common.stackSmall}>
              <p className={common.mutedText}>{trans("myProfile.brand.howBody")}</p>
              {published ? (
                <>
                  {/* Read-only: the brand update doesn't take is_discoverable (Phase 0). */}
                  <div className={styles.switchRow}>
                    <Switch
                      checked={profile.is_discoverable}
                      disabled
                      aria-label={trans("myProfile.discoverable")}
                      aria-describedby="brand-discoverable-note"
                    />
                    <span>
                      <strong>{trans("myProfile.discoverable")}</strong> ·{" "}
                      {trans(
                        profile.is_discoverable
                          ? "myProfile.brand.discoverableOn"
                          : "myProfile.brand.discoverableOff",
                      )}
                    </span>
                  </div>
                  <p id="brand-discoverable-note" className={common.hint}>
                    {trans("myProfile.brand.discoverableReadOnly")}
                  </p>
                </>
              ) : (
                <p className={common.hint}>{trans("myProfile.brand.unpublished")}</p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHead
              title={trans("myProfile.completenessTitle")}
              action={<span className={styles.percent}>{Math.round(score * 100)}%</span>}
            />
            <CardContent className={common.stackSmall}>
              <p className={common.hint}>
                {published
                  ? trans("myProfile.brand.publishedLine")
                  : trans("myProfile.publishNeeds", { threshold: Math.round(threshold * 100) })}
              </p>
              <CompletenessBar score={score} threshold={threshold} label={trans("myProfile.completenessTitle")} />
              <ul className={styles.checklist}>
                {BRAND_SECTIONS.map(({ section, titleKey }) => {
                  const done = brandSectionStatus(profile, section) === SectionStatus.Done;
                  return (
                    <li key={section} className={styles.checkItem}>
                      {done ? (
                        <Check aria-hidden className={common.iconSuccess} />
                      ) : (
                        <Circle aria-hidden className={common.iconMuted} />
                      )}
                      <span className={done ? undefined : common.mutedText}>{trans(titleKey)}</span>
                    </li>
                  );
                })}
              </ul>
            </CardContent>
          </Card>

          <Card>
            <CardHead
              title={trans("myProfile.brand.accountsTitle")}
              action={<EditLink to={setup.accounts} label={trans("myProfile.brand.editAccounts")} />}
            />
            <CardContent>
              {profile.social_accounts.length ? (
                <ul className={styles.accounts}>
                  {profile.social_accounts.map((account) => (
                    <li key={account.id} className={styles.account}>
                      <PlatformIcon platform={account.platform} variant="tile" size="sm" />
                      <span className={styles.accountText}>
                        {platformName(account.platform)} · @{account.handle}{" "}
                        {account.verified_by_oauth ? (
                          <Badge className={common.badgeSuccess}>{trans("myProfile.verified")}</Badge>
                        ) : (
                          <Badge variant="secondary">{trans("myProfile.brand.addedByHandle")}</Badge>
                        )}
                        {account.metrics?.followers != null && (
                          <span className={common.mutedText}>
                            {" · "}
                            {audienceText(account.platform, account.metrics.followers)}
                          </span>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={common.mutedText}>{trans("myProfile.brand.noAccounts")}</p>
              )}
            </CardContent>
          </Card>

          {/* Documents feed Knowledge (RAG): the card is hidden with RAG off. */}
          {isRagEnabled() && (
            <Card>
              <CardHead
                title={trans("myProfile.brand.docsTitle")}
                action={
                  <Link
                    to={paths.dashboard.knowledge}
                    className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.edit)}
                  >
                    {trans("myProfile.brand.openKnowledge")}
                  </Link>
                }
              />
              <CardContent className={common.stackTight}>
                {docs.length ? (
                  <p>
                    {trans("myProfile.brand.docsCounts", {
                      ready: count(DocumentIngestStatus.Ready),
                      reading: count(DocumentIngestStatus.Pending, DocumentIngestStatus.Processing),
                      failed: count(DocumentIngestStatus.Failed),
                    })}
                  </p>
                ) : (
                  <p className={common.mutedText}>{trans("myProfile.brand.noDocs")}</p>
                )}
                <p className={common.hint}>{trans("myProfile.brand.docsHint")}</p>
              </CardContent>
            </Card>
          )}
        </aside>
      </div>
    </>
  );
}

// D11 · Brand profile (owner view): the B16 layout with an Edit link on every card.
export function BrandProfilePage() {
  const request = useApi((signal) => brandService.getMine(signal), { immediate: true });
  const { navigateTo } = useAppNavigate();
  const profile = request.data ?? null;

  if (request.error) return <ErrorScreen error={request.error} onRetry={() => void request.execute()} />;
  if (!request.data && request.isLoading) return <PageLoader />;

  const score = brandCompletenessScore(profile);
  const threshold = profile?.completeness.publish_threshold ?? 0.6;

  return (
    <div className={styles.root}>
      {score < threshold && (
        <Alert className={styles.finish}>
          <Info aria-hidden />
          <AlertTitle>{trans("myProfile.brand.finishTitle")}</AlertTitle>
          <AlertDescription>
            {trans("myProfile.finishBody", {
              threshold: Math.round(threshold * 100),
              percent: Math.round(score * 100),
            })}
          </AlertDescription>
          <AlertAction>
            <Button size="sm" onClick={() => navigateTo(pathForBrandStep(resumeBrandStep(profile)))}>
              {trans("myProfile.finishAction")}
              <ArrowRight data-icon="inline-end" />
            </Button>
          </AlertAction>
        </Alert>
      )}
      {profile && <Profile profile={profile} />}
    </div>
  );
}

export { BrandProfilePage as Component };
