import {
  Bookmark,
  BookmarkCheck,
  CalendarCheck,
  EyeOff,
  Eye,
  Film,
  Flag,
  Heart,
  Layers,
  Lock,
  MessageSquareQuote,
  Play,
  Quote,
  ReceiptText,
  Send,
  Sparkles,
  Users,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuthStore } from "@/features/auth/authStore";
import { bundleTotal } from "@/features/creators/cardTotal";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { type TranslationKey, lookup } from "@/i18n/translate";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus } from "@/services/Campaigns/types";
import { creatorService } from "@/services/Creators/creatorService";
import {
  AvailabilityStatus,
  Platform,
  type CreatorPublicView,
  type RateCardItem,
  type SocialAccount,
} from "@/services/Creators/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { plural } from "@/utils/plural";

import { Breadcrumb, type Crumb } from "../campaigns/discovery/Breadcrumb";
import { MatchBadge } from "../campaigns/discovery/DualScore";
import { OfferCard } from "../campaigns/discovery/OfferCard";
import {
  compactNumber,
  deliverableLabel,
  initials,
  ordinal,
  percent,
  platformLabel,
  shortDate,
} from "../campaigns/discovery/format";
import { useShortlist } from "../campaigns/discovery/useShortlist";
import styles from "./CreatorProfilePage.module.scss";

const PLATFORM_ORDER: Platform[] = [
  Platform.Instagram,
  Platform.YouTube,
  Platform.Bluesky,
  Platform.FACEBOOK,
];

function primaryAccount(accounts: SocialAccount[]): SocialAccount | null {
  return (
    [...accounts].sort((a, b) => (b.metrics?.followers ?? -1) - (a.metrics?.followers ?? -1))[0] ??
    null
  );
}

const DAY = 86_400_000;
const DATES_SHOWN = 3;

interface DateRange {
  start: string;
  end: string;
}

/** Open ranges that have not ended, with back-to-back ones joined into one stretch. */
function openStretches(ranges: { start_date: string; end_date: string }[]): DateRange[] {
  const today = new Date().toISOString().slice(0, 10);
  const sorted = ranges
    .filter((r) => r.end_date >= today)
    .map((r) => ({ start: r.start_date, end: r.end_date }))
    .sort((a, b) => a.start.localeCompare(b.start));
  const out: DateRange[] = [];
  for (const r of sorted) {
    const last = out[out.length - 1];
    if (last && new Date(r.start).getTime() - new Date(last.end).getTime() <= DAY) {
      if (r.end > last.end) last.end = r.end;
    } else out.push({ ...r });
  }
  return out;
}

/** How the creator's open dates sit against the campaign's window. */
function windowFit(
  stretches: DateRange[],
  from: string | null,
  to: string | null,
): "clear" | "partly" | "closed" | null {
  if (!from && !to) return null;
  const start = from ?? to ?? "";
  const end = to ?? from ?? "";
  if (stretches.some((s) => s.start <= start && s.end >= end)) return "clear";
  if (stretches.some((s) => s.start <= end && s.end >= start)) return "partly";
  return "closed";
}

/** Clusters that carry the same label are one topic to a brand: their shares add up. */
function mergeClusters(clusters: { label: string; share: number }[]) {
  const byLabel = new Map<string, number>();
  for (const c of clusters) {
    const label = c.label.trim();
    byLabel.set(label, (byLabel.get(label) ?? 0) + c.share);
  }
  return [...byLabel.entries()]
    .map(([label, share]) => ({ label, share }))
    .sort((a, b) => b.share - a.share);
}

// E04 · A creator as a brand sees them: verified numbers with dates, what they actually make,
// their prices against the campaign's cap, recent work, availability, their own rules, and what
// the brand cannot see. With ?campaign_id the page shows the match for that campaign.
export function CreatorProfilePage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const campaignId = params.get("campaign_id") ?? "";
  const role = useAuthStore((state) => state.activeRole);
  const shortlist = useShortlist(campaignId);
  const [allDates, setAllDates] = useState(false);
  const [pickedCampaign, setPickedCampaign] = useState("");

  const profile = useApi(
    (signal) => creatorService.publicView(signal, id, campaignId || undefined),
    { immediate: true },
  );
  const campaign = useApi((signal) => campaignService.get(signal, campaignId), {
    immediate: Boolean(campaignId),
  });
  const campaigns = useApi((signal) => campaignService.listMine(signal, CampaignStatus.Published), {
    immediate: role === "BRAND" && !campaignId,
  });

  const c: CreatorPublicView | undefined = profile.data;
  const campaignData = campaign.data;
  const deliverables = useMemo(
    () => campaignData?.requirements.content_types ?? [],
    [campaignData],
  );
  const cap = campaign.data?.requirements.max_rate_inr ?? null;
  const bundle = useMemo(
    () => (c ? bundleTotal(c.rate_card, deliverables) : null),
    [c, deliverables],
  );

  if (profile.error)
    return <ErrorScreen error={profile.error} onRetry={() => void profile.execute()} />;
  if (!c) return <PageLoader />;

  const primary = primaryAccount(c.social_accounts);
  const verified = c.social_accounts.some((a) => a.verified_by_oauth);
  const connected = new Set(c.social_accounts.map((a) => a.platform));
  const notConnected = PLATFORM_ORDER.filter((p) => p !== Platform.FACEBOOK && !connected.has(p));
  const offered = c.rate_card.filter((r) => r.offered);
  const stretches = openStretches(
    c.availability.filter((a) => a.status === AvailabilityStatus.Available),
  );
  const fit = windowFit(stretches, campaignData?.starts_on ?? null, campaignData?.ends_on ?? null);
  const slotsUsed = c.collaborations.active;
  const atCapacity = Boolean(c.max_campaigns_month) && slotsUsed >= (c.max_campaigns_month ?? 0);
  const match = c.match;
  const clusters = mergeClusters(c.clusters);
  const topics = [...new Set(c.content_topics)].slice(0, 6);
  const shortlisted = shortlist.has(c.id);
  const flagged = Boolean(match && match.eligibility_status !== "PASS");

  const crumbs: Crumb[] = campaignId
    ? [
        { label: trans("creatorView.crumbCampaigns"), to: paths.dashboard.campaigns },
        {
          label: campaign.data?.title ?? "…",
          to: paths.dashboard.campaignDetail(campaignId),
        },
        {
          label: trans("creatorView.crumbDiscover"),
          to: paths.dashboard.campaignRecommendations(campaignId),
        },
        { label: c.display_name },
      ]
    : [
        { label: trans("creatorView.back"), to: paths.dashboard.recommendations },
        { label: c.display_name },
      ];

  return (
    <section className={styles.root}>
      <div className={styles.top}>
        <Breadcrumb items={crumbs} />
        {role === "BRAND" && !c.is_me ? (
          <div className={common.rowWrap}>
            {match && campaignId ? (
              <Link
                to={paths.dashboard.campaignWhyCreator(campaignId, c.id)}
                className={buttonVariants({ variant: "ghost" })}
              >
                <Sparkles data-icon="inline-start" />
                {match.rank
                  ? trans("creatorView.whyRanked", { rank: ordinal(match.rank) })
                  : trans("creatorView.whyThis")}
              </Link>
            ) : null}
            {campaignId ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => shortlist.toggle(c.id)}
                aria-pressed={shortlisted}
              >
                {shortlisted ? (
                  <BookmarkCheck data-icon="inline-start" />
                ) : (
                  <Bookmark data-icon="inline-start" />
                )}
                {shortlisted ? trans("creatorView.shortlisted") : trans("creatorView.shortlist")}
              </Button>
            ) : null}
            {campaignId && atCapacity ? (
              <Button type="button" disabled>
                <Send data-icon="inline-start" />
                {trans("creatorView.invite")}
              </Button>
            ) : campaignId ? (
              <Link
                to={paths.dashboard.campaignInvite(campaignId, [c.id])}
                className={buttonVariants({ variant: "default" })}
              >
                <Send data-icon="inline-start" />
                {trans("creatorView.invite")}
              </Link>
            ) : null}
          </div>
        ) : null}
      </div>

      {role === "BRAND" && !c.is_me && campaignId && atCapacity ? (
        <Alert className={common.calloutMuted}>
          <AlertDescription>{trans("creatorView.atCapacity")}</AlertDescription>
        </Alert>
      ) : null}

      <header className={styles.identity}>
        <div className={styles.who}>
          <span className={styles.avatar} aria-hidden>
            {initials(c.display_name)}
          </span>
          <div className={common.stackSmall}>
            <h1 className={styles.nameLine}>
              {c.display_name}
              {verified ? (
                <Badge className={common.badgeSuccess}>{trans("creatorView.verified")}</Badge>
              ) : (
                <Badge variant="outline">{trans("creatorView.selfReported")}</Badge>
              )}
              {flagged ? (
                <Badge className={common.badgeWarning}>
                  <Flag aria-hidden />
                  {trans("creatorView.flagged")}
                </Badge>
              ) : null}
            </h1>
            <p className={common.mutedText}>
              {[
                primary ? `@${primary.handle}` : null,
                c.city,
                c.languages.join(", ").toUpperCase() || null,
                c.responds_within_hours
                  ? trans("creatorView.repliesIn", { h: c.responds_within_hours })
                  : null,
                c.gender ? trans(`creatorView.gender.${c.gender}` as never) || null : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {c.headline ? <p>{c.headline}</p> : null}
          </div>
        </div>
        <div className={styles.matchBox}>
          {match ? (
            <>
              <span className={common.hint}>{trans("creatorView.matchFor")}</span>
              <MatchBadge value={match.reciprocal} large />
            </>
          ) : null}
          <span className={styles.platforms}>
            {c.social_accounts.map((a) => (
              <PlatformIcon key={a.id} platform={a.platform} />
            ))}
            {notConnected.length ? (
              <span className={common.hint}>
                {trans("creatorView.notConnected", {
                  list: notConnected
                    .map(platformLabel)
                    .join(", "),
                })}
              </span>
            ) : null}
          </span>
        </div>
      </header>

      <div className={styles.stats}>
        <Stat
          icon={<Users className={common.iconMuted} aria-hidden />}
          label={trans("creatorView.stats.followers")}
          value={
            primary?.metrics?.followers != null ? compactNumber(primary.metrics.followers) : "—"
          }
          note={
            primary
              ? primary.verified_by_oauth
                ? trans("creatorView.stats.verifiedVia", {
                    platform: platformLabel(primary.platform),
                    date: shortDate(primary.metrics?.captured_at ?? primary.last_synced_at),
                  })
                : trans("creatorView.stats.publicVia", {
                    platform: platformLabel(primary.platform),
                  })
              : trans("creatorView.noAccounts")
          }
        />
        <Stat
          icon={<Eye className={common.iconMuted} aria-hidden />}
          label={trans("creatorView.stats.medianViews")}
          value={
            primary?.metrics?.median_views != null
              ? compactNumber(Math.round(primary.metrics.median_views))
              : "—"
          }
          note={
            primary?.metrics?.sample_size
              ? trans("creatorView.stats.sample", { n: primary.metrics.sample_size })
              : ""
          }
        />
        <Stat
          icon={<Heart className={common.iconMuted} aria-hidden />}
          label={trans("creatorView.stats.engagement")}
          value={
            primary?.metrics?.engagement_rate != null
              ? `${(primary.metrics.engagement_rate * 100).toFixed(1)} %`
              : "—"
          }
          note={
            primary?.metrics?.average_likes != null
              ? trans("creatorView.stats.avgLikes", {
                  n: compactNumber(Math.round(primary.metrics.average_likes)),
                })
              : ""
          }
        />
        <Stat
          icon={<Film className={common.iconMuted} aria-hidden />}
          label={trans("creatorView.stats.posts30")}
          value={
            primary?.metrics?.posts_last_30_days != null
              ? String(primary.metrics.posts_last_30_days)
              : "—"
          }
          note={c.social_accounts
            .filter((a) => a !== primary && a.metrics?.followers != null)
            .map((a) =>
              trans("creatorView.stats.alsoOn", {
                platform: platformLabel(a.platform),
                n: compactNumber(a.metrics?.followers ?? 0),
              }),
            )
            .join(" · ")}
        />
      </div>

      <div className={styles.columns}>
        <div className={styles.main}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Layers className={common.iconMuted} aria-hidden />
                {trans("creatorView.makesTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {clusters.length ? (
                <ul className={styles.clusters}>
                  {clusters.map((cl) => (
                    <li key={cl.label} className={styles.cluster}>
                      <span className={common.mutedText}>{cl.label}</span>
                      <span className={styles.clusterBar} aria-hidden>
                        <span
                          className={styles.clusterFill}
                          style={{ width: `${Math.round(cl.share * 100)}%` }}
                        />
                      </span>
                      <span className={mergeClassProp(common.numeric, styles.clusterValue)}>
                        {percent(cl.share)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={common.hint}>{trans("creatorView.noClusters")}</p>
              )}
              <div className={styles.makesFooter}>
                <span className={styles.chips}>
                  {[...new Set(c.categories)].map((cat) => (
                    <Badge key={`category-${cat}`} variant="secondary">
                      {cat}
                    </Badge>
                  ))}
                  {topics.map((t) => (
                    <Badge key={`topic-${t}`} variant="outline">
                      {t}
                    </Badge>
                  ))}
                  {!c.categories.length && !topics.length ? (
                    <span className={common.hint}>{trans("creatorView.noTopics")}</span>
                  ) : null}
                </span>
                {c.content_formats.length ? (
                  <span className={common.hint}>
                    {trans("creatorView.formats", {
                      list: c.content_formats
                        .map((f) => trans(`creatorView.format.${f}` as never) || f)
                        .join(", "),
                    })}
                  </span>
                ) : null}
              </div>
              <p className={styles.note}>
                {clusters.length
                  ? trans("creatorView.makesNote")
                  : trans("creatorView.makesNoteTags")}
                {match?.semantic != null
                  ? ` ${trans("creatorView.briefSimilarity", { value: percent(match.semantic) })}`
                  : ""}
              </p>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Film className={common.iconMuted} aria-hidden />
                {trans("creatorView.postsTitle")}
              </CardTitle>
              <CardDescription>{trans("creatorView.postsBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              {c.recent_content.length ? (
                <ul className={styles.posts}>
                  {c.recent_content.map((p) => (
                    <li key={p.id} className={styles.post}>
                      <span className={styles.postThumb} aria-hidden>
                        <Play className={common.iconMuted} />
                      </span>
                      <div className={styles.postBody}>
                        <p className={styles.postMeta}>
                          <span>{shortDate(p.published_at)}</span>
                          {p.platform ? <PlatformIcon platform={p.platform} /> : null}
                          {p.media_type ? <span>{mediaLabel(p.media_type)}</span> : null}
                          <Badge
                            variant="outline"
                            className={
                              p.organic_or_sponsored === "SPONSORED"
                                ? common.badgeWarning
                                : undefined
                            }
                          >
                            {p.organic_or_sponsored === "SPONSORED"
                              ? trans("creatorView.sponsored")
                              : trans("creatorView.organic")}
                          </Badge>
                        </p>
                        <p className={styles.postCaption}>
                          {p.caption || trans("creatorView.noCaption")}
                        </p>
                      </div>
                      <span className={mergeClassProp(common.hint, common.numeric)}>
                        {[
                          p.view_count != null
                            ? trans("creatorView.views", { n: compactNumber(p.view_count) })
                            : null,
                          p.like_count != null
                            ? trans("creatorView.likes", { n: compactNumber(p.like_count) })
                            : null,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={common.hint}>{trans("creatorView.noPosts")}</p>
              )}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Quote className={common.iconMuted} aria-hidden />
                {trans("creatorView.rulesTitle")}
              </CardTitle>
              <CardDescription>{trans("creatorView.rulesBody")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {c.collaboration_types.length ? (
                <p className={styles.chips}>
                  {c.collaboration_types.map((t) => (
                    <Badge key={t} variant="secondary">
                      {trans(`creatorView.collab.${t}` as never) || t}
                    </Badge>
                  ))}
                </p>
              ) : null}
              {c.values_statement ? (
                <blockquote className={styles.rulesQuote}>{c.values_statement}</blockquote>
              ) : (
                <p className={common.hint}>{trans("creatorView.noValues")}</p>
              )}
              {campaign.data?.requirements.mandatory_constraints.length ? (
                <p className={common.hint}>
                  {trans("creatorView.yourRules", {
                    list: campaign.data.requirements.mandatory_constraints.join("; "),
                  })}
                </p>
              ) : null}
            </CardContent>
          </Card>
        </div>

        <div className={styles.side}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ReceiptText className={common.iconMuted} aria-hidden />
                {trans("creatorView.ratesTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {offered.length ? (
                PLATFORM_ORDER.filter((p) => offered.some((r) => r.platform === p)).map((p) => (
                  <div key={p}>
                    <p className={styles.platformHead}>
                      <PlatformIcon platform={p} />
                      {platformLabel(p)}
                    </p>
                    <ul className={styles.rates}>
                      {offered
                        .filter((r) => r.platform === p)
                        .map((r, i) => (
                          <RateRow key={`${r.format}-${i}`} rate={r} />
                        ))}
                    </ul>
                  </div>
                ))
              ) : (
                <p className={common.hint}>{trans("creatorView.noRates")}</p>
              )}
              {offered.some((r) => !r.platform) ? (
                <ul className={styles.rates}>
                  {offered
                    .filter((r) => !r.platform)
                    .map((r, i) => (
                      <RateRow key={`${r.format}-${i}`} rate={r} />
                    ))}
                </ul>
              ) : null}
              {c.bundles.filter((b) => b.active).length ? (
                <>
                  <p className={styles.platformHead}>{trans("creatorView.bundles")}</p>
                  <ul className={styles.rates}>
                    {c.bundles
                      .filter((b) => b.active)
                      .map((b, i) => (
                        <li key={b.id ?? `${b.name}-${i}`} className={styles.rate}>
                          <span>{b.name}</span>
                          <span className={common.numeric}>{formatCurrency(b.price_inr)}</span>
                        </li>
                      ))}
                  </ul>
                </>
              ) : null}
              {campaignId ? (
                <div className={styles.bundle}>
                  <span className={common.stackSmall}>
                    <span className={common.eyebrow}>{trans("creatorView.yourBundle")}</span>
                    <span className={common.hint}>
                      {deliverables
                        .map(deliverableLabel)
                        .join(" + ") || trans("creatorView.noDeliverables")}
                    </span>
                  </span>
                  <span className={styles.bundleValue}>
                    <span className={mergeClassProp(common.numeric, styles.bundleAmount)}>
                      {bundle !== null ? formatCurrency(bundle) : "—"}
                    </span>
                    <span className={common.hint}>
                      {bundle === null
                        ? trans("creatorView.noCardRate")
                        : cap === null
                          ? trans("creatorView.cardRate")
                          : bundle === cap
                            ? trans("creatorView.equalsCap")
                            : bundle < cap
                              ? trans("creatorView.underCap", {
                                  amount: formatCurrency(cap - bundle),
                                })
                              : trans("creatorView.overCap", {
                                  amount: formatCurrency(bundle - cap),
                                })}
                    </span>
                  </span>
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <CalendarCheck className={common.iconMuted} aria-hidden />
                {stretches.length
                  ? trans("creatorView.availableTitle")
                  : trans("creatorView.availabilityTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.facts}>
              <div className={styles.fact}>
                <span className={styles.factLabel}>{trans("creatorView.dates")}</span>
                <span className={common.stackTight}>
                  {stretches.length
                    ? (allDates ? stretches : stretches.slice(0, DATES_SHOWN)).map((a) => (
                        <span key={a.start}>
                          {trans("creatorView.openRange", {
                            from: shortDate(a.start),
                            to: shortDate(a.end),
                          })}
                        </span>
                      ))
                    : trans("creatorView.noDates")}
                  {stretches.length > DATES_SHOWN ? (
                    <button
                      type="button"
                      className={mergeClassProp(common.link, styles.moreDates)}
                      onClick={() => setAllDates((v) => !v)}
                    >
                      {allDates
                        ? trans("creatorView.showFewerDates")
                        : trans("creatorView.showAllDates", { count: stretches.length })}
                    </button>
                  ) : null}
                  {fit ? (
                    <span
                      className={
                        fit === "clear"
                          ? styles.windowClear
                          : fit === "partly"
                            ? styles.windowPartly
                            : styles.windowClosed
                      }
                    >
                      {trans(
                        fit === "clear"
                          ? "creatorView.windowClear"
                          : fit === "partly"
                            ? "creatorView.windowPartly"
                            : "creatorView.windowClosed",
                        {
                          from: shortDate(campaignData?.starts_on) || "…",
                          to: shortDate(campaignData?.ends_on) || "…",
                        },
                      )}
                    </span>
                  ) : null}
                </span>
              </div>
              <div className={styles.fact}>
                <span className={styles.factLabel}>{trans("creatorView.capacity")}</span>
                <span className={common.stackSmall}>
                  <span>
                    {c.max_campaigns_month
                      ? trans("creatorView.slots", {
                          used: slotsUsed,
                          total: c.max_campaigns_month,
                        })
                      : plural(slotsUsed, "creatorView.slotsUnsetOne", "creatorView.slotsUnset")}
                  </span>
                  {c.max_campaigns_month ? (
                    <span className={styles.capacityBar} aria-hidden>
                      <span
                        className={styles.capacityFill}
                        style={{
                          width: `${Math.min(100, Math.round((slotsUsed / c.max_campaigns_month) * 100))}%`,
                        }}
                      />
                    </span>
                  ) : null}
                </span>
              </div>
              <div className={styles.fact}>
                <span className={styles.factLabel}>{trans("creatorView.replyTime")}</span>
                <span>
                  {c.responds_within_hours
                    ? trans("creatorView.within", { h: c.responds_within_hours })
                    : trans("creatorView.replyUnknown")}
                </span>
              </div>
            </CardContent>
          </Card>

          {role === "BRAND" && !c.is_me && !campaignId ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <MessageSquareQuote className={common.iconMuted} aria-hidden />
                  {trans("creatorView.inviteTitle")}
                </CardTitle>
                <CardDescription>{trans("creatorView.inviteBody")}</CardDescription>
              </CardHeader>
              <CardContent className={common.stackSmall}>
                {(campaigns.data ?? []).length ? (
                  <div className={common.rowWrap}>
                    {(campaigns.data ?? []).map((camp) => (
                      <Button
                        key={camp.id}
                        type="button"
                        size="sm"
                        variant={pickedCampaign === camp.id ? "default" : "outline"}
                        onClick={() => setPickedCampaign(camp.id)}
                      >
                        {camp.title}
                      </Button>
                    ))}
                  </div>
                ) : (
                  <p className={common.hint}>{trans("creatorView.noCampaigns")}</p>
                )}
                {pickedCampaign ? (
                  <OfferCard mode="invite" campaignId={pickedCampaign} creatorId={c.id} />
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {!c.is_me ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <EyeOff className={common.iconMuted} aria-hidden />
                  {trans("creatorView.hiddenTitle")}
                </CardTitle>
              </CardHeader>
              <CardContent className={styles.hidden}>
                {(["minRate", "blocked", "contact"] as const).map((k) => (
                  <p key={k} className={styles.hiddenRow}>
                    <span className={common.row}>
                      <Lock className={common.iconSmall} aria-hidden />
                      {trans(`creatorView.hiddenRows.${k}`)}
                    </span>
                    <Badge variant="outline">{trans("creatorView.hiddenBadge")}</Badge>
                  </p>
                ))}
                <p className={common.hint}>{trans("creatorView.hiddenNote")}</p>
              </CardContent>
            </Card>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function Stat({
  icon,
  label,
  value,
  note,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  note: string;
}) {
  return (
    <div className={styles.stat}>
      <span className={mergeClassProp(common.row, common.hint)}>
        {icon}
        {label}
      </span>
      <span className={styles.statValue}>{value}</span>
      {note ? <span className={common.hint}>{note}</span> : null}
    </div>
  );
}

/** REEL -> "Reel"; an unknown type in plain lower case. */
function mediaLabel(code: string): string {
  const key = `creatorView.mediaType.${code.toUpperCase()}` as TranslationKey;
  return lookup(key) ?? code.replace(/_/g, " ").toLowerCase();
}

function RateRow({ rate }: { rate: RateCardItem }) {
  const key = `creatorView.rateFormat.${rate.format}` as TranslationKey;
  return (
    <li className={styles.rate}>
      <span className={styles.rateName}>
        {rate.label ?? lookup(key) ?? rate.format.replace(/_/g, " ").toLowerCase()}
        {rate.is_negotiable ? (
          <Badge variant="outline">{trans("creatorView.negotiable")}</Badge>
        ) : null}
      </span>
      <span className={common.numeric}>
        {rate.rate_amount != null ? formatCurrency(rate.rate_amount) : "—"}
      </span>
    </li>
  );
}

export { CreatorProfilePage as Component };
