import { Activity, ArrowRight, CalendarDays, CircleCheck, CircleDashed, Clock3, Handshake, Inbox, Sparkles, Wallet } from "lucide-react";
import { useEffect } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { MatchPill } from "@/features/matching/MatchParts";
import { dateWindow, rupees, shortDate } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { AvailabilityStatus, type CreatorProfile, Platform, SocialAccountStatus } from "@/services/Creators/types";
import { matchingService } from "@/services/Matching/matchingService";
import common from "@/common.module.scss";

import styles from "./CreatorDashboard.module.scss";

const PLATFORM_NAMES: Record<string, string> = { INSTAGRAM: "Instagram", YOUTUBE: "YouTube", BLUESKY: "Bluesky" };

const partOfDay = (): string => {
  const hour = new Date().getHours();
  return trans(hour < 12 ? "matching.creatorHome.morning" : hour < 17 ? "matching.creatorHome.afternoon" : "matching.creatorHome.evening");
};

/** B10 Creator home (v9), shown once the profile is at least 60 % complete. Matches come from the
 * creator's stored opportunities; proposals and collaborations arrive in a later release. */
export function CreatorDashboard({ profile }: { profile: CreatorProfile }) {
  const matchingOn = isMatchingV2Enabled();
  const feed = useApi(matchingService.opportunities);
  const { execute } = feed;
  useEffect(() => {
    if (matchingOn) void execute(0);
  }, [execute, matchingOn]);

  const recommended = feed.data?.recommended ?? [];
  const top = recommended.slice(0, 3);
  const strong = recommended.filter((row) => row.reciprocal_score >= 0.7).length;
  const complete = Math.round(profile.completeness.score * 100);
  const firstName = profile.display_name.split(" ")[0] ?? profile.display_name;
  const today = new Date();
  const monthStart = new Date(today.getFullYear(), today.getMonth(), 1);
  const monthEnd = new Date(today.getFullYear(), today.getMonth() + 1, 0);
  const blocked = profile.availability.filter(
    (range) =>
      range.status !== AvailabilityStatus.Available &&
      new Date(range.start_date) <= monthEnd &&
      new Date(range.end_date) >= monthStart,
  );
  const connected = new Set(profile.social_accounts.map((account) => account.platform));
  const prefs = profile.preferences;

  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <div className={common.stackTight}>
          <p className={common.pageEyebrow}>
            {today.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}
          </p>
          <h1 className={common.pageTitle}>{trans("matching.creatorHome.greeting", { part: partOfDay(), name: firstName })}</h1>
          <p className={common.pageDescription}>
            {trans("matching.creatorHome.subtitle", { complete, count: recommended.length })}
          </p>
        </div>
        <Link to={paths.dashboard.opportunities} className={buttonVariants()}>
          <Sparkles aria-hidden />
          {trans("matching.creatorHome.browse")}
        </Link>
      </header>

      <div className={styles.stats}>
        <Stat icon={Inbox} label={trans("matching.creatorHome.needsReply")} value="–" hint={trans("matching.creatorHome.laterHint")} />
        <Stat icon={Handshake} label={trans("matching.creatorHome.active")} value="–" hint={trans("matching.creatorHome.laterHint")} />
        <Stat
          icon={Sparkles}
          label={trans("matching.creatorHome.newMatches")}
          value={matchingOn ? String(recommended.length) : "–"}
          hint={matchingOn ? trans("matching.creatorHome.newMatchesHint", { count: strong }) : "–"}
        />
        <Stat icon={Wallet} label={trans("matching.creatorHome.booked")} value="–" hint={trans("matching.creatorHome.laterHint")} />
      </div>

      <div className={styles.layout}>
        <div className={styles.main}>
          <Card>
            <CardHeader className={styles.cardHead}>
              <div>
                <CardTitle>{trans("matching.creatorHome.waitingTitle")}</CardTitle>
                <CardDescription>{trans("matching.creatorHome.waitingHint")}</CardDescription>
              </div>
              <Link to={paths.dashboard.proposals} className={styles.headLink}>
                {trans("matching.creatorHome.allProposals")}
                <ArrowRight aria-hidden className={common.iconSmall} />
              </Link>
            </CardHeader>
            <CardContent>
              <p className={styles.empty}>
                <CircleCheck aria-hidden className={common.iconSmall} />
                {trans("matching.creatorHome.caughtUp")}
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className={styles.cardHead}>
              <div>
                <CardTitle>{trans("matching.creatorHome.topTitle")}</CardTitle>
                <CardDescription>{trans("matching.creatorHome.topHint")}</CardDescription>
              </div>
              <Link to={paths.dashboard.opportunities} className={styles.headLink}>
                {trans("matching.creatorHome.allOpportunities")}
                <ArrowRight aria-hidden className={common.iconSmall} />
              </Link>
            </CardHeader>
            <CardContent className={styles.tableWrap}>
              {top.length === 0 ? (
                <p className={common.hint}>{trans("matching.creatorHome.noMatches")}</p>
              ) : (
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>{trans("matching.creatorHome.colCampaign")}</th>
                      <th>{trans("matching.creatorHome.colBrand")}</th>
                      <th>{trans("matching.creatorHome.colTotal")}</th>
                      <th>{trans("matching.creatorHome.colMatch")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {top.map((row) => (
                      <tr key={row.campaign_id}>
                        <td>
                          <span className={styles.campaign}>{row.title}</span>
                          <span className={common.hint}>{dateWindow(row.starts_on, row.ends_on)}</span>
                        </td>
                        <td>{row.brand_name ?? "–"}</td>
                        <td>
                          {row.price.ask != null ? `₹${rupees(row.price.ask)}` : "–"}{" "}
                          {row.budget_per_creator != null && (
                            <span className={common.hint}>{trans("matching.creatorHome.ofCap", { amount: rupees(row.budget_per_creator) })}</span>
                          )}
                        </td>
                        <td>
                          <MatchPill value={row.reciprocal_score} label={false} />
                        </td>
                        <td className={styles.right}>
                          <Link to={paths.dashboard.match(row.campaign_id, row.creator_id)} className={buttonVariants({ variant: "outline", size: "sm" })}>
                            {trans("matching.creatorHome.open")}
                          </Link>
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
              <CardTitle>{trans("matching.creatorHome.progressTitle")}</CardTitle>
            </CardHeader>
            <CardContent>
              <p className={common.hint}>{trans("matching.creatorHome.progressEmpty")}</p>
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader className={styles.cardHead}>
              <CardTitle className={common.cardTitleWithIcon}>
                <Activity aria-hidden className={common.iconMuted} />
                {trans("matching.creatorHome.healthTitle")}
              </CardTitle>
              <Badge variant="outline" className={profile.is_discoverable ? common.badgeSuccess : common.badgeWarning}>
                {trans(profile.is_discoverable ? "matching.creatorHome.discoverable" : "matching.creatorHome.notDiscoverable")}
              </Badge>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <div className={styles.progressRow}>
                <span>{trans("matching.creatorHome.complete")}</span>
                <Progress value={complete} aria-label={trans("matching.creatorHome.complete")} className={styles.progress} />
                <span className={common.numeric}>{complete}%</span>
              </div>
              <ul className={styles.accounts}>
                {profile.social_accounts.map((account) => {
                  const name = PLATFORM_NAMES[account.platform] ?? account.platform;
                  const broken = account.status === SocialAccountStatus.Expired || account.status === SocialAccountStatus.Failed;
                  return (
                    <li key={account.id}>
                      {broken ? <Clock3 aria-hidden className={common.iconWarning} /> : <CircleCheck aria-hidden className={common.iconSuccess} />}
                      <span className={styles.accountText}>
                        {account.status === SocialAccountStatus.Expired
                          ? trans("matching.creatorHome.expired", { platform: name })
                          : account.status === SocialAccountStatus.Failed
                            ? trans("matching.creatorHome.failed", { platform: name })
                            : account.last_synced_at
                              ? trans("matching.creatorHome.synced", { platform: name, date: shortDate(account.last_synced_at) })
                              : trans("matching.creatorHome.notSynced", { platform: name })}
                      </span>
                      {broken && (
                        <Link to={paths.dashboard.creatorSetup.accounts} className={styles.reconnect}>
                          {trans("matching.creatorHome.reconnect")}
                        </Link>
                      )}
                    </li>
                  );
                })}
                {[Platform.Instagram, Platform.YouTube, Platform.Bluesky]
                  .filter((platform) => !connected.has(platform))
                  .map((platform) => (
                    <li key={platform}>
                      <CircleDashed aria-hidden className={common.iconMuted} />
                      <Link to={paths.dashboard.creatorSetup.accounts} className={styles.accountText}>
                        {trans("matching.creatorHome.connect", { platform: PLATFORM_NAMES[platform] })}
                      </Link>
                      <span className={common.hint}>{trans("matching.creatorHome.optional")}</span>
                    </li>
                  ))}
              </ul>
              <Link to={paths.dashboard.profile} className={buttonVariants({ variant: "outline", size: "sm" })}>
                {trans("matching.creatorHome.editProfile")}
              </Link>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <CalendarDays aria-hidden className={common.iconMuted} />
                {trans("matching.creatorHome.monthTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <dl className={styles.facts}>
                <div>
                  <dt>{trans("matching.creatorHome.slots")}</dt>
                  <dd>
                    {prefs.max_campaigns_month != null
                      ? trans("matching.creatorHome.slotsValue", { count: prefs.max_campaigns_month })
                      : trans("matching.creatorHome.slotsNone")}
                  </dd>
                </div>
                <div>
                  <dt>{trans("matching.creatorHome.blocked")}</dt>
                  <dd>
                    {blocked.length
                      ? blocked.map((range) => dateWindow(range.start_date, range.end_date)).join(", ")
                      : trans("matching.creatorHome.blockedNone")}
                  </dd>
                </div>
                <div>
                  <dt>{trans("matching.creatorHome.reply")}</dt>
                  <dd>
                    {prefs.responds_within_hours != null
                      ? trans("matching.creatorHome.replyValue", { hours: prefs.responds_within_hours })
                      : trans("matching.creatorHome.notSet")}
                  </dd>
                </div>
                <div>
                  <dt>{trans("matching.creatorHome.floor")}</dt>
                  <dd>
                    {prefs.min_rate_inr != null
                      ? trans("matching.creatorHome.floorValue", { amount: rupees(prefs.min_rate_inr) })
                      : trans("matching.creatorHome.notSet")}
                  </dd>
                </div>
              </dl>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

function Stat({ icon: Icon, label, value, hint }: { icon: typeof Inbox; label: string; value: string; hint: string }) {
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
