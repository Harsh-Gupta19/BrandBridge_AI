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

import { ShareBar } from "../ShareBar";

function StatTile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="grid content-start gap-0.5 rounded-lg border p-3">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="font-heading text-xl font-bold">{value}</span>
      <span className="text-xs text-muted-foreground">{detail}</span>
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
    <Card className="[--card-spacing:--spacing(6)]">
      <CardContent className="grid gap-5">
        <div className="flex flex-wrap items-start gap-4">
          <Avatar className="size-14">
            {profile.profile_image_url ? (
              <AvatarImage src={profile.profile_image_url} alt="" />
            ) : null}
            <AvatarFallback className="bg-success text-lg font-semibold text-success-foreground">
              {initials(profile.display_name)}
            </AvatarFallback>
          </Avatar>
          <div className="grid min-w-0 flex-1 gap-1">
            <p className="flex flex-wrap items-center gap-2">
              <span className="font-heading text-lg font-bold">{profile.display_name}</span>
              {verified ? (
                <Badge className="bg-success/15 text-success">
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
                <Badge key={account.id} variant="outline" className="font-normal">
                  <PlatformIcon platform={account.platform} size="sm" />
                  {platformName(account.platform)}
                </Badge>
              ))}
            </p>
            {profile.headline ? (
              <p className="text-sm text-muted-foreground">{profile.headline}</p>
            ) : null}
            <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
              {profile.city ? (
                <span className="flex items-center gap-1">
                  <MapPin className="size-3.5" aria-hidden />
                  {profile.city}
                </span>
              ) : null}
              {profile.languages.length ? (
                <span className="flex items-center gap-1">
                  <Languages className="size-3.5" aria-hidden />
                  {profile.languages.map((code) => code.toUpperCase()).join(" · ")}
                </span>
              ) : null}
              {prefs.collaboration_types.length ? (
                <span className="flex items-center gap-1">
                  <Handshake className="size-3.5" aria-hidden />
                  {prefs.collaboration_types.map(collaborationLabel).join(" · ")}
                </span>
              ) : null}
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {profile.categories.map((category) => (
              <Badge key={category} className="bg-primary/10 text-primary">
                {categoryLabel(category)}
              </Badge>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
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

        <div className="grid gap-6 md:grid-cols-2">
          <div className="grid content-start gap-3">
            <p className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
              {trans("creatorSetup.review.makesTitle")}
            </p>
            {topics.length ? (
              topics.map((topic) => (
                <ShareBar key={topic.label} label={topic.label} share={topic.share} />
              ))
            ) : (
              <p className="text-xs text-muted-foreground">
                {trans("creatorSetup.review.topicsEmpty")}
              </p>
            )}
            {prefs.values_statement ? (
              <div className="grid gap-2 pt-2">
                <p className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                  {trans("creatorSetup.review.wordsTitle")}
                </p>
                <blockquote className="rounded-r-lg border-l-4 border-success bg-success/10 px-4 py-3 text-sm">
                  “{prefs.values_statement}”
                </blockquote>
              </div>
            ) : null}
          </div>

          <div className="grid content-start gap-2">
            <p className="flex items-baseline justify-between text-xs font-semibold tracking-wider text-muted-foreground uppercase">
              {trans("creatorSetup.review.ratesTitle")}
              {cheapest != null ? (
                <span className="text-sm tracking-normal text-foreground normal-case">
                  {trans("creatorSetup.review.from", { amount: formatCurrency(cheapest) })}
                </span>
              ) : null}
            </p>
            {offered.length ? (
              <ul className="grid divide-y text-sm">
                {offered.map((item) => (
                  <li key={rateKey(item)} className="flex items-center gap-2 py-1.5">
                    {item.platform ? <PlatformIcon platform={item.platform} size="sm" /> : null}
                    <span className="flex-1">{rateLabel(item)}</span>
                    <span className="font-medium tabular-nums">
                      {formatCurrency(item.rate_amount ?? 0)}
                    </span>
                  </li>
                ))}
                {bundles.map((bundle) => (
                  <li key={bundle.id} className="flex items-center gap-2 py-1.5">
                    <Badge className="bg-success/15 text-success">
                      {trans("creatorSetup.review.bundle")}
                    </Badge>
                    <span className="flex-1">{bundle.name}</span>
                    <span className="font-medium tabular-nums">
                      {formatCurrency(bundle.price_inr)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-muted-foreground">
                {trans("creatorSetup.review.ratesEmpty")}
              </p>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
