import { BadgeCheck, Globe, Handshake, Languages, MapPin, UserPen } from "lucide-react";

import { PlatformIcon } from "@/components/PlatformIcon";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import {
  categoryLabel,
  collaborationLabel,
  platformInfo,
  platformName,
  rateKey,
  rateLabel,
} from "@/features/creators/setup/catalog";
import { toTaxonomyIds } from "@/features/taxonomy/categories";
import {
  formatCompact,
  formatPercent,
  formatShortDate,
  initials,
} from "@/features/creators/setup/format";
import { toIsoDate } from "@/features/creators/setup/availability";
import { trans } from "@/i18n";
import { ContentAnalysisStatus, type CreatorProfile } from "@/services/Creators/types";
import { formatCurrency } from "@/utils/formatCurrency";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { ShareBar } from "../ShareBar";

import styles from "./CreatorCardPreview.module.scss";

function StatTile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className={styles.stat}>
      <span className={common.hint}>{label}</span>
      <span className={styles.statValue}>{value}</span>
      <span className={common.hint}>{detail}</span>
    </div>
  );
}

const dateOf = (iso: string | null | undefined) =>
  iso ? formatShortDate(toIsoDate(new Date(iso))) : "—";

// The public creator card, exactly as brands see it in search results and invitations.
export function CreatorCardPreview({ profile }: { profile: CreatorProfile }) {
  const accounts = profile.social_accounts;
  const verified = accounts.some((account) => account.verified_by_oauth);
  const withMedian = accounts.find((account) => account.metrics?.median_views != null);
  const withEngagement = accounts.find((account) => account.metrics?.engagement_rate != null);
  const offered = profile.rate_card.filter((item) => item.offered && item.rate_amount);
  const cheapest = offered.length
    ? Math.min(...offered.map((item) => item.rate_amount ?? 0))
    : null;
  const bundles = profile.bundles.filter((bundle) => bundle.active);
  const topics =
    profile.content_analysis.status === ContentAnalysisStatus.Ready
      ? profile.content_analysis.topics
      : [];
  const prefs = profile.preferences;

  return (
    <Card className={common.cardRoomy}>
      <CardContent className={styles.body}>
        <div className={styles.identity}>
          <Avatar className={styles.avatar}>
            {profile.profile_image_url ? (
              <AvatarImage src={profile.profile_image_url} alt="" />
            ) : null}
            <AvatarFallback className={styles.avatarFallback}>
              {initials(profile.display_name)}
            </AvatarFallback>
          </Avatar>
          <div className={styles.identityText}>
            <p className={common.rowWrap}>
              <span className={styles.name}>{profile.display_name}</span>
              {verified ? (
                <Badge className={common.badgeSuccess}>
                  <BadgeCheck aria-hidden />
                  {trans("creatorSetup.review.verified")}
                </Badge>
              ) : accounts.length ? (
                <Badge variant="outline">
                  <Globe aria-hidden />
                  {trans("creatorSetup.review.publicData")}
                </Badge>
              ) : (
                <Badge variant="outline">
                  <UserPen aria-hidden />
                  {trans("creatorSetup.review.selfReported")}
                </Badge>
              )}
              {accounts.map((account) => (
                <Badge key={account.id} variant="outline" className={styles.accountBadge}>
                  <PlatformIcon platform={account.platform} size="sm" />
                  {platformName(account.platform)}
                </Badge>
              ))}
            </p>
            {profile.headline ? (
              <p className={common.mutedText}>{profile.headline}</p>
            ) : null}
            <p className={styles.facts}>
              {profile.city ? (
                <span className={styles.fact}>
                  <MapPin className={common.iconSmall} aria-hidden />
                  {profile.city}
                </span>
              ) : null}
              {profile.languages.length ? (
                <span className={styles.fact}>
                  <Languages className={common.iconSmall} aria-hidden />
                  {profile.languages.map((code) => code.toUpperCase()).join(" · ")}
                </span>
              ) : null}
              {prefs.collaboration_types.length ? (
                <span className={styles.fact}>
                  <Handshake className={common.iconSmall} aria-hidden />
                  {prefs.collaboration_types.map(collaborationLabel).join(" · ")}
                </span>
              ) : null}
            </p>
          </div>
          <div className={styles.categories}>
            {toTaxonomyIds(profile.categories).ids.map((category) => (
              <Badge key={category} className={styles.category}>
                {categoryLabel(category)}
              </Badge>
            ))}
          </div>
        </div>

        <div className={styles.stats}>
          {accounts.map((account) => (
            <StatTile
              key={account.id}
              label={trans(platformInfo(account.platform).audienceKey)}
              value={formatCompact(account.metrics?.followers)}
              detail={trans("creatorSetup.review.statDate", {
                platform: platformName(account.platform),
                date: dateOf(account.metrics?.captured_at),
              })}
            />
          ))}
          {withMedian?.metrics ? (
            <StatTile
              label={trans("creatorSetup.metrics.medianViews")}
              value={formatCompact(withMedian.metrics.median_views)}
              detail={trans("creatorSetup.metrics.perPost", {
                count: withMedian.metrics.sample_size ?? 30,
              })}
            />
          ) : null}
          {withEngagement?.metrics ? (
            <StatTile
              label={trans("creatorSetup.metrics.engagement")}
              value={formatPercent(withEngagement.metrics.engagement_rate)}
              detail={platformName(withEngagement.platform)}
            />
          ) : null}
          {prefs.responds_within_hours ? (
            <StatTile
              label={trans("creatorSetup.review.replies")}
              value={trans("creatorSetup.review.repliesValue", {
                hours: prefs.responds_within_hours,
              })}
              detail={trans("creatorSetup.review.selfReported")}
            />
          ) : null}
        </div>

        <Separator />

        <div className={styles.columns}>
          <div className={styles.makes}>
            <p className={common.eyebrow}>
              {trans("creatorSetup.review.makesTitle")}
            </p>
            {topics.length ? (
              topics.map((topic) => (
                <ShareBar key={topic.label} label={topic.label} share={topic.share} />
              ))
            ) : (
              <p className={common.hint}>
                {trans("creatorSetup.review.topicsEmpty")}
              </p>
            )}
            {prefs.values_statement ? (
              <div className={styles.words}>
                <p className={common.eyebrow}>
                  {trans("creatorSetup.review.wordsTitle")}
                </p>
                <blockquote className={common.valuesQuote}>
                  “{prefs.values_statement}”
                </blockquote>
              </div>
            ) : null}
          </div>

          <div className={styles.rates}>
            <p className={mergeClassProp(common.eyebrow, styles.ratesHeading)}>
              {trans("creatorSetup.review.ratesTitle")}
              {cheapest != null ? (
                <span className={styles.fromPrice}>
                  {trans("creatorSetup.review.from", { amount: formatCurrency(cheapest) })}
                </span>
              ) : null}
            </p>
            {offered.length ? (
              <ul className={styles.rateList}>
                {offered.map((item) => (
                  <li key={rateKey(item)} className={styles.rate}>
                    {item.platform ? <PlatformIcon platform={item.platform} size="sm" /> : null}
                    <span className={common.grow}>{rateLabel(item)}</span>
                    <span className={styles.ratePrice}>
                      {formatCurrency(item.rate_amount ?? 0)}
                    </span>
                  </li>
                ))}
                {bundles.map((bundle) => (
                  <li key={bundle.id} className={styles.rate}>
                    <Badge className={common.badgeSuccess}>
                      {trans("creatorSetup.review.bundle")}
                    </Badge>
                    <span className={common.grow}>{bundle.name}</span>
                    <span className={styles.ratePrice}>
                      {formatCurrency(bundle.price_inr)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className={common.hint}>
                {trans("creatorSetup.review.ratesEmpty")}
              </p>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
