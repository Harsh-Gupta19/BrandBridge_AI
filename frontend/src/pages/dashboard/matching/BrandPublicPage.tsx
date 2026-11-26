import { ArrowDown, AtSign, BadgeCheck, Bell, Building2, Globe, Lock, Package, ShieldCheck } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Crumbs, InitialsAvatar, MatchPill } from "@/features/matching/MatchParts";
import { bundleText, dateWindow, initials, rupees, ruleName, toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { Platform } from "@/services/Creators/types";
import { matchingService } from "@/services/Matching/matchingService";
import common from "@/common.module.scss";

import styles from "./BrandPublicPage.module.scss";

const PLATFORMS = [Platform.Instagram, Platform.YouTube] as const;

/** B16 Brand page, creator view (v9): public fields only, the brand's open campaigns with the
 * creator's stored match, active products and the accounts the brand added. */
export function BrandPublicPage() {
  const { id = "" } = useParams();
  const brand = useApi(matchingService.brandPublic);
  const { execute } = brand;
  useEffect(() => {
    void execute(id);
  }, [execute, id]);

  if (brand.error && brand.error.status === 404)
    return (
      <div className={styles.root}>
        <Crumbs items={[{ label: trans("matching.brandPage.crumbSearch"), to: paths.dashboard.search }, { label: trans("matching.brandPage.crumbBrands") }]} />
        <Card>
          <CardHeader>
            <CardTitle className={common.cardTitleWithIcon}>
              <Lock aria-hidden className={common.iconMuted} />
              {trans("matching.brandPage.unpublishedTitle")}
            </CardTitle>
            <CardDescription>{trans("matching.brandPage.unpublishedText")}</CardDescription>
          </CardHeader>
          <CardContent>
            <Link to={paths.dashboard.opportunities} className={buttonVariants({ variant: "outline" })}>
              {trans("matching.detail.opportunities")}
            </Link>
          </CardContent>
        </Card>
      </div>
    );
  if (brand.error) return <ErrorScreen error={brand.error} onRetry={() => void execute(id)} />;
  if (!brand.data) return <PageLoader />;
  const data = brand.data;
  const accounts = data.accounts ?? [];
  const campaigns = data.open_campaigns ?? [];
  const products = data.products ?? [];
  const website = data.website_url?.replace(/^https?:\/\//, "").replace(/\/$/, "");
  const viewer = data.viewer_creator_id ?? null;

  return (
    <div className={styles.root}>
      <Crumbs
        items={[
          { label: trans("matching.brandPage.crumbSearch"), to: paths.dashboard.search },
          { label: trans("matching.brandPage.crumbBrands") },
          { label: data.brand_name },
        ]}
      />
      <header className={styles.header}>
        <div className={styles.identity}>
          {data.logo_uri ? (
            // A logo that fails to load falls back to the initials.
            <Avatar className={styles.logo}>
              <AvatarImage src={data.logo_uri} alt="" />
              <AvatarFallback>{initials(data.brand_name)}</AvatarFallback>
            </Avatar>
          ) : (
            <InitialsAvatar name={data.brand_name} tone={toneOf(data.id)} square />
          )}
          <div className={common.stackTight}>
            <h1 className={common.pageTitle}>{data.brand_name}</h1>
            <p className={common.pageDescription}>
              {[data.vertical_name ?? data.industry, data.city, website].filter(Boolean).join(" · ")}
            </p>
            {accounts.length === 0 && (
              <p className={styles.noAccounts}>
                <Badge variant="outline">{trans("matching.brandPage.noAccounts")}</Badge>
                <span className={common.hint}>{trans("matching.brandPage.noAccountsHint")}</span>
              </p>
            )}
          </div>
        </div>
        <div className={common.rowWrap}>
          <Button variant="outline" disabled title={trans("matching.brandPage.followLater")}>
            <Bell aria-hidden />
            {trans("matching.brandPage.follow")}
          </Button>
          <a href="#open-campaigns" className={buttonVariants()}>
            <ArrowDown aria-hidden />
            {trans("matching.brandPage.seeCampaigns")}
          </a>
        </div>
      </header>

      <div className={styles.layout}>
        <div className={styles.main}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Building2 aria-hidden className={common.iconMuted} />
                {trans("matching.brandPage.about")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className={styles.about}>{data.description || trans("matching.brandPage.noDescription")}</p>
            </CardContent>
          </Card>

          <Card id="open-campaigns">
            <CardHeader>
              <CardTitle>{trans("matching.brandPage.openTitle")}</CardTitle>
              <CardDescription>{trans("matching.brandPage.openHint")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.tableWrap}>
              {campaigns.length === 0 ? (
                <p className={common.hint}>{trans("matching.brandPage.noOpen")}</p>
              ) : (
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>{trans("matching.brandPage.colCampaign")}</th>
                      <th>{trans("matching.brandPage.colProduct")}</th>
                      <th>{trans("matching.brandPage.colWindow")}</th>
                      <th className={styles.right}>{trans("matching.brandPage.colMatch")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {campaigns.map((campaign) => (
                      <tr key={campaign.id}>
                        <td>
                          <span className={styles.campaign}>{campaign.title}</span>
                          <span className={common.hint}>
                            {[
                              bundleText(campaign.deliverables),
                              campaign.budget_per_creator != null
                                ? trans("matching.brandPage.cap", { amount: rupees(campaign.budget_per_creator) })
                                : null,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        </td>
                        <td>{campaign.product ?? "–"}</td>
                        <td>{dateWindow(campaign.starts_on, campaign.ends_on)}</td>
                        <td className={styles.right}>
                          {campaign.your_match != null ? (
                            <MatchPill value={campaign.your_match} label={false} />
                          ) : (
                            <span className={common.hint}>
                              {campaign.not_eligible.length
                                ? trans("matching.brandPage.notEligible", { rules: campaign.not_eligible.map(ruleName).join(", ") })
                                : trans("matching.brandPage.notScored")}
                            </span>
                          )}
                        </td>
                        <td className={styles.right}>
                          {campaign.your_match != null && viewer ? (
                            <Link to={paths.dashboard.match(campaign.id, viewer)} className={buttonVariants({ variant: "outline", size: "sm" })}>
                              {trans("matching.brandPage.open")}
                            </Link>
                          ) : campaign.not_eligible.length ? (
                            <Link to={paths.dashboard.opportunities} className={common.link}>
                              {trans("matching.brandPage.why")}
                            </Link>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Package aria-hidden className={common.iconMuted} />
                {trans("matching.brandPage.productsTitle")}
              </CardTitle>
              <CardDescription>{trans("matching.brandPage.productsHint")}</CardDescription>
            </CardHeader>
            <CardContent>
              {products.length === 0 ? (
                <p className={common.hint}>{trans("matching.brandPage.noProducts")}</p>
              ) : (
                <ul className={styles.products}>
                  {products.map((product) => (
                    <li key={product.name}>
                      <span className={styles.productIcon}>
                        <Package aria-hidden className={common.iconSmall} />
                      </span>
                      <span className={styles.productName}>{product.name}</span>
                      <span className={common.numeric}>{product.price_inr != null ? `₹${rupees(product.price_inr)}` : ""}</span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ShieldCheck aria-hidden className={common.iconMuted} />
                {trans("matching.brandPage.trackTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <p className={styles.about}>{trans("matching.brandPage.trackEmpty")}</p>
              <p className={common.hint}>{trans("matching.brandPage.trackHint")}</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <AtSign aria-hidden className={common.iconMuted} />
                {trans("matching.brandPage.findTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <ul className={styles.accounts}>
                {PLATFORMS.map((platform) => {
                  const account = accounts.find((a) => a.platform === platform);
                  return (
                    <li key={platform}>
                      <PlatformIcon platform={platform} />
                      <span className={styles.accountName}>
                        {account?.handle ?? trans(`matching.discover.platformNames.${platform}`)}
                      </span>
                      {account ? (
                        account.verified && (
                          <Badge variant="outline" className={common.badgeSuccess}>
                            <BadgeCheck aria-hidden />
                            {trans("matching.brandPage.signedIn")}
                          </Badge>
                        )
                      ) : (
                        <span className={common.hint}>{trans("matching.brandPage.notAdded")}</span>
                      )}
                    </li>
                  );
                })}
                {website && (
                  <li>
                    <Globe aria-hidden className={common.iconSmall} />
                    <a className={styles.accountName} href={data.website_url ?? undefined} target="_blank" rel="noreferrer">
                      {website}
                    </a>
                  </li>
                )}
              </ul>
              <p className={common.hint}>{trans("matching.brandPage.findHint")}</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Lock aria-hidden className={common.iconMuted} />
                {trans("matching.brandPage.rulesTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className={styles.about}>{trans("matching.brandPage.rulesText")}</p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

export { BrandPublicPage as Component };
