import { BadgeCheck, Bookmark, CalendarDays, Eye, EyeOff, Flag, Heart, Layers, Lock, Play, Quote, ReceiptText, Send, Sparkles, Users } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { deliverableLabel } from "@/features/campaigns/campaignFlow";
import { Crumbs, InitialsAvatar, MatchPill } from "@/features/matching/MatchParts";
import { bundleText, compactCount, dateWindow, rupees, ruleName, shortDate, toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { Deliverable } from "@/services/Campaigns/types";
import { Platform } from "@/services/Creators/types";
import { matchingService } from "@/services/Matching/matchingService";
import type { CreatorBrandView } from "@/services/Matching/types";
import common from "@/common.module.scss";

import styles from "./CreatorBrandViewPage.module.scss";

const PLATFORM_NAMES: Record<string, string> = { INSTAGRAM: "Instagram", YOUTUBE: "YouTube", BLUESKY: "Bluesky" };
const asPlatform = (p: string): Platform | null =>
  (Object.values(Platform) as string[]).includes(p) ? (p as Platform) : null;

const ordinal = (n: number | null): string => {
  if (n == null) return "–";
  const tail = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${tail}`;
};

/** E04 Discover · Creator profile, brand view (v9): public facts only, read for one campaign. */
export function CreatorBrandViewPage() {
  const { id = "", creatorId = "" } = useParams();
  const view = useApi(matchingService.creatorForBrand);
  const { execute } = view;
  useEffect(() => {
    void execute(id, creatorId);
  }, [execute, id, creatorId]);

  if (view.error) return <ErrorScreen error={view.error} onRetry={() => void execute(id, creatorId)} />;
  if (!view.data) return <PageLoader />;
  return <Profile data={view.data} />;
}

function Profile({ data }: { data: CreatorBrandView }) {
  const best = [...data.accounts].sort((a, b) => (b.followers ?? 0) - (a.followers ?? 0))[0];
  const withViews = data.accounts.find((a) => a.median_views != null);
  const withEngagement = data.accounts.find((a) => a.engagement_rate != null);
  const platformsSeen = new Set(data.accounts.map((a) => a.platform));
  const ratesBy = data.rates.reduce<Record<string, CreatorBrandView["rates"]>>((acc, rate) => {
    (acc[rate.platform] ??= []).push(rate);
    return acc;
  }, {});
  const { ask, budget } = data.price;
  const capLine =
    ask == null || budget == null
      ? null
      : Math.abs(ask - budget) < 1
        ? trans("matching.profile.equalsCap")
        : ask < budget
          ? trans("matching.profile.underCap", { amount: rupees(budget - ask) })
          : trans("matching.profile.overCap", { amount: rupees(ask - budget) });
  const window = dateWindow(data.starts_on, data.ends_on);

  return (
    <div className={styles.root}>
      <div className={styles.topBar}>
        <Crumbs
          items={[
            { label: trans("matching.discover.crumbCampaigns"), to: paths.dashboard.campaigns },
            { label: data.campaign_title, to: paths.dashboard.campaignDetail(data.campaign_id) },
            { label: trans("matching.discover.crumbDiscover"), to: paths.dashboard.campaignRecommendations(data.campaign_id) },
            { label: data.display_name },
          ]}
        />
        <div className={common.rowWrap}>
          {data.rank != null && (
            <Link to={paths.dashboard.match(data.campaign_id, data.creator_id)} className={styles.accentLink}>
              <Sparkles aria-hidden className={common.iconSmall} />
              {trans("matching.profile.whyRanked", { rank: ordinal(data.rank) })}
            </Link>
          )}
          <Button variant="outline" disabled title={trans("matching.profile.later")}>
            <Bookmark aria-hidden />
            {trans("matching.profile.shortlisted")}
          </Button>
          <Button disabled title={trans("matching.profile.later")}>
            <Send aria-hidden />
            {trans("matching.profile.invite")}
          </Button>
        </div>
      </div>

      <Card>
        <CardContent className={styles.identity}>
          <InitialsAvatar name={data.display_name} tone={toneOf(data.creator_id)} />
          <div className={styles.identityText}>
            <h1 className={styles.name}>
              {data.display_name}
              {data.verified && (
                <Badge variant="outline" className={common.badgeSuccess}>
                  <BadgeCheck aria-hidden />
                  {trans("matching.discover.verified")}
                </Badge>
              )}
              {data.review_reasons.length > 0 && (
                <Badge variant="outline" className={common.badgeWarning}>
                  <Flag aria-hidden />
                  {trans(data.review_reasons.length === 1 ? "matching.discover.flags" : "matching.discover.flagsMany", { count: data.review_reasons.length })}
                </Badge>
              )}
            </h1>
            <p className={common.hint}>
              {[best?.handle ? `@${best.handle}` : null, data.city, data.languages.join(", ").toUpperCase(), data.responds_within_hours != null ? trans("matching.profile.replyValue", { hours: data.responds_within_hours }) : null]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {data.headline && <p className={styles.headline}>{data.headline}</p>}
          </div>
          <div className={styles.matchSide}>
            {data.reciprocal_score != null ? (
              <span className={styles.matchRow}>
                <span className={common.hint}>{trans("matching.profile.matchFor")}</span>
                <MatchPill value={data.reciprocal_score} label={false} large />
              </span>
            ) : (
              <span className={common.hint}>{trans("matching.profile.leftOutBy", { rules: data.excluded_by.map(ruleName).join(", ") })}</span>
            )}
            <span className={styles.platforms}>
              {data.accounts.map((a) => {
                const platform = asPlatform(a.platform);
                return platform ? <PlatformIcon key={`${a.platform}-${a.handle}`} platform={platform} /> : null;
              })}
              {(["BLUESKY", "YOUTUBE", "INSTAGRAM"] as const)
                .filter((p) => !platformsSeen.has(p))
                .slice(0, 1)
                .map((p) => (
                  <span key={p} className={common.hint}>
                    {trans("matching.profile.notConnected", { platform: PLATFORM_NAMES[p] })}
                  </span>
                ))}
            </span>
          </div>
        </CardContent>
      </Card>

      <div className={styles.stats}>
        <Stat
          icon={Users}
          label={trans("matching.profile.followers")}
          value={compactCount(best?.followers)}
          hint={best ? trans("matching.profile.followersHint", { source: best.verified ? trans("matching.profile.verifiedVia", { platform: PLATFORM_NAMES[best.platform] ?? best.platform }) : trans("matching.profile.publicData"), date: shortDate(best.as_of) }) : "–"}
        />
        <Stat icon={Eye} label={trans("matching.profile.medianViews")} value={compactCount(withViews?.median_views)} hint={withViews?.posts_sampled ? trans("matching.profile.medianHint", { count: withViews.posts_sampled }) : "–"} />
        <Stat
          icon={Heart}
          label={trans("matching.profile.engagement")}
          value={withEngagement?.engagement_rate != null ? `${(withEngagement.engagement_rate * 100).toFixed(1)} %` : "–"}
          hint={withEngagement ? trans("matching.profile.engagementHint", { platform: PLATFORM_NAMES[withEngagement.platform] ?? withEngagement.platform }) : "–"}
        />
        <Stat icon={CalendarDays} label={trans("matching.profile.posts")} value={String(data.accounts.length)} hint={trans("matching.profile.postsHint")} />
      </div>

      <div className={styles.layout}>
        <div className={styles.main}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Layers aria-hidden className={common.iconMuted} />
                {trans("matching.profile.makesTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <div className={styles.chips}>
                {[...data.categories, ...data.content_topics].map((tag) => (
                  <Badge key={tag} variant="outline">
                    {tag}
                  </Badge>
                ))}
              </div>
              {data.content_formats.length > 0 && (
                <p className={common.hint}>{trans("matching.profile.formats", { list: data.content_formats.map((f) => f.toLowerCase().replace(/_/g, " ")).join(", ") })}</p>
              )}
              <p className={styles.note}>{trans("matching.profile.makesHint")}</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Play aria-hidden className={common.iconMuted} />
                {trans("matching.profile.recentTitle")}
              </CardTitle>
              <CardDescription>{trans("matching.profile.recentHint")}</CardDescription>
            </CardHeader>
            <CardContent>
              {data.recent_posts.length === 0 ? (
                <p className={common.hint}>{trans("matching.profile.noPosts")}</p>
              ) : (
                <ul className={styles.posts}>
                  {data.recent_posts.map((post, index) => (
                    <li key={`${post.published_at}-${index}`}>
                      <span className={styles.thumb}>
                        <Play aria-hidden className={common.iconSmall} />
                      </span>
                      <span className={styles.postText}>
                        <span className={styles.postMeta}>
                          {[shortDate(post.published_at), post.media_type?.toLowerCase()].filter(Boolean).join(" · ")}
                          <Badge variant="outline" className={post.sponsored ? common.badgeWarning : undefined}>
                            {trans(post.sponsored ? "matching.profile.sponsored" : "matching.profile.organic")}
                          </Badge>
                        </span>
                        <span className={styles.caption}>{post.caption || "—"}</span>
                      </span>
                      {post.views != null && <span className={common.hint}>{trans("matching.profile.views", { count: compactCount(post.views) })}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Quote aria-hidden className={common.iconMuted} />
                {trans("matching.profile.rulesTitle")}
              </CardTitle>
              <CardDescription>{trans("matching.profile.rulesHint")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stackTight}>
              {data.content_restrictions.length > 0 ? (
                <div className={styles.chips}>
                  {data.content_restrictions.map((rule) => (
                    <Badge key={rule} variant="outline" className={common.badgeSuccess}>
                      {rule}
                    </Badge>
                  ))}
                </div>
              ) : (
                <p className={common.hint}>{trans("matching.profile.noRules")}</p>
              )}
              {data.values_statement && <blockquote className={styles.quote}>{data.values_statement}</blockquote>}
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ReceiptText aria-hidden className={common.iconMuted} />
                {trans("matching.profile.rateTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              {data.rates.length === 0 && <p className={common.hint}>{trans("matching.profile.noRates")}</p>}
              {Object.entries(ratesBy).map(([platform, rates]) => (
                <div key={platform} className={styles.rateGroup}>
                  <p className={styles.rateHead}>{PLATFORM_NAMES[platform] ?? platform}</p>
                  <ul className={styles.rates}>
                    {rates.map((rate) => (
                      <li key={`${rate.content_type}-${rate.label}`}>
                        <span>
                          {rate.label || deliverableLabel(`${platform}_${rate.content_type}` as Deliverable)}
                          {rate.negotiable && (
                            <Badge variant="outline" className={styles.negotiable}>
                              {trans("matching.profile.negotiable")}
                            </Badge>
                          )}
                        </span>
                        <span className={common.numeric}>₹{rupees(rate.amount)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              {data.deliverables.length > 0 && ask != null && (
                <div className={styles.bundle}>
                  <span>
                    <span className={styles.bundleTitle}>{trans("matching.profile.bundle")}</span>
                    <span className={common.hint}>{bundleText(data.deliverables)}</span>
                  </span>
                  <span className={styles.bundleRight}>
                    <span className={styles.bundleAmount}>₹{rupees(ask)}</span>
                    {capLine && <span className={styles.bundleCap}>{capLine}</span>}
                  </span>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <CalendarDays aria-hidden className={common.iconMuted} />
                {trans("matching.profile.availableTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <dl className={styles.facts}>
                <div>
                  <dt>{trans("matching.profile.dates")}</dt>
                  <dd>
                    {data.blocked.length === 0
                      ? trans("matching.profile.clear", { window })
                      : trans("matching.profile.blockedDays", { ranges: data.blocked.map((b) => dateWindow(b.starts_on, b.ends_on)).join(", ") })}
                  </dd>
                </div>
                <div>
                  <dt>{trans("matching.profile.capacity")}</dt>
                  <dd>
                    {data.max_campaigns_month != null
                      ? trans("matching.profile.capacityValue", { count: data.max_campaigns_month })
                      : trans("matching.profile.capacityNone")}
                  </dd>
                </div>
                {data.responds_within_hours != null && (
                  <div>
                    <dt>{trans("matching.profile.reply")}</dt>
                    <dd>{trans("matching.profile.replyValue", { hours: data.responds_within_hours })}</dd>
                  </div>
                )}
              </dl>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <EyeOff aria-hidden className={common.iconMuted} />
                {trans("matching.profile.hiddenTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <ul className={styles.hiddenList}>
                {(["hiddenFloor", "hiddenBlocked", "hiddenContact"] as const).map((key) => (
                  <li key={key}>
                    <Lock aria-hidden className={common.iconSmall} />
                    <span>{trans(`matching.profile.${key}`)}</span>
                    <Badge variant="outline">{trans("matching.profile.hidden")}</Badge>
                  </li>
                ))}
              </ul>
              <p className={common.hint}>{trans("matching.profile.hiddenHint")}</p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

function Stat({ icon: Icon, label, value, hint }: { icon: typeof Users; label: string; value: string; hint: string }) {
  return (
    <Card>
      <CardContent className={styles.stat}>
        <p className={styles.statLabel}>
          <Icon aria-hidden className={common.iconSmall} />
          {label}
        </p>
        <p className={styles.statValue}>{value}</p>
        <p className={common.hint}>{hint}</p>
      </CardContent>
    </Card>
  );
}

export { CreatorBrandViewPage as Component };
