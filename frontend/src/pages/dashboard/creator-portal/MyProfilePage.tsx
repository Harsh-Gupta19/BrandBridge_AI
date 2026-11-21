import {
  CalendarDays,
  Check,
  CheckCircle2,
  Circle,
  CircleAlert,
  Clock,
  Eye,
  IndianRupee,
  Layers,
  Pencil,
  Plug,
  RefreshCw,
  ShieldCheck,
  Unplug,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  audienceText,
  categoryLabel,
  collaborationLabel,
  exclusionLabel,
  languageLabel,
  platformName,
  rateLabel,
  TRAVEL_SCOPES,
} from "@/features/creators/setup/catalog";
import { formatDate, formatShortDate, toWholePercent } from "@/features/creators/setup/format";
import { canPublish, SETUP_SECTIONS } from "@/features/creators/setup/setupFlow";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import {
  AvailabilityStatus,
  CreatorProfileStatus,
  CreatorSetupSection,
  CreatorSetupStep,
  Platform,
  SectionStatus,
  SocialAccountStatus,
  type CreatorProfile,
  type CreatorProfileWrite,
  type SocialAccount,
} from "@/services/Creators/types";
import { integrationService } from "@/services/Integrations/integrationService";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import styles from "./MyProfilePage.module.scss";

type Tab = "overview" | "accounts" | "profile" | "rates" | "values";

const TABS: Tab[] = ["overview", "accounts", "profile", "rates", "values"];

/** The platforms a creator can connect, in the order the setup shows them. */
const CREATOR_PLATFORMS = [Platform.Instagram, Platform.YouTube, Platform.Bluesky];

/** A connection ending within a week needs the creator's attention (same rule as B10). */
const EXPIRY_WARNING_MS = 7 * 86_400_000;
const DAY_MS = 86_400_000;

const SECTION_STATUS_KEY: Record<SectionStatus, TranslationKey> = {
  [SectionStatus.Done]: "myProfilePage.completeness.statusDone",
  [SectionStatus.InProgress]: "myProfilePage.completeness.statusInProgress",
  [SectionStatus.NotStarted]: "myProfilePage.completeness.statusNotStarted",
};

const SECTION_EDIT: Record<CreatorSetupSection, string> = {
  [CreatorSetupSection.Connect]: paths.dashboard.creatorSetup.accounts,
  [CreatorSetupSection.Profile]: paths.dashboard.creatorSetup.basics,
  [CreatorSetupSection.Rates]: paths.dashboard.creatorSetup.ratesAvailability,
  [CreatorSetupSection.Values]: paths.dashboard.creatorSetup.values,
};

function joinOr(values: string[]) {
  return values.length ? values.join(", ") : trans("myProfilePage.empty");
}

function dotted(parts: (string | null | undefined | false)[]) {
  return parts.filter(Boolean).join(" · ");
}

/** One-line hint under each completeness section, built from the profile itself. */
function sectionHint(p: CreatorProfile, section: CreatorSetupSection) {
  switch (section) {
    case CreatorSetupSection.Connect:
      return dotted([
        trans("myProfilePage.completeness.connectHint", { count: p.social_accounts.length }),
        p.social_accounts.map((a) => platformName(a.platform)).join(", "),
      ]);
    case CreatorSetupSection.Profile:
      return trans("myProfilePage.completeness.profileHint", {
        count: p.categories.length,
        formats: p.content_formats.length + p.custom_formats.length,
      });
    case CreatorSetupSection.Rates: {
      const priced = p.rate_card.filter((r) => r.offered && r.rate_amount).length;
      const cap = p.preferences.max_campaigns_month;
      return dotted([
        trans("myProfilePage.completeness.ratesHint", { count: priced }),
        cap ? trans("myProfilePage.completeness.ratesCapacity", { count: cap }) : null,
      ]);
    }
    case CreatorSetupSection.Values:
      return trans("myProfilePage.completeness.valuesHint", {
        count: p.preferences.excluded_categories.length,
      });
  }
}

/** "MEDIA_CREATOR" -> "Media creator": the platform's own account type, readable. */
function accountTypeLabel(value: string | null) {
  if (!value) return null;
  const text = value.replace(/_/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The permission as stored; "public_data" (an account added by handle) gets plain words. */
function permissionLabel(value: string) {
  return value === "public_data" ? trans("myProfilePage.accounts.publicOnly") : value;
}

type Health = "ok" | "expiring" | "expired" | "failed";

function accountHealth(a: SocialAccount, now: number): Health {
  if (a.status === SocialAccountStatus.Failed) return "failed";
  const ends = a.token_expires_at ? Date.parse(a.token_expires_at) : null;
  if (a.status === SocialAccountStatus.Expired || (ends !== null && ends <= now)) return "expired";
  if (ends !== null && ends < now + EXPIRY_WARNING_MS) return "expiring";
  return "ok";
}

// B13 · My profile: whether brands can find me, completeness by section, a summary of each
// setup section with Edit, and the connected accounts with their connection status.
export function MyProfilePage() {
  // The open tab lives in the URL (?tab=accounts), so "Reconnect" on the home page and
  // "Review my floor" on Opportunities land on the right one, and Back returns to it.
  const [params, setParams] = useSearchParams();
  const wanted = params.get("tab");
  const tab: Tab = TABS.includes(wanted as Tab) ? (wanted as Tab) : "overview";
  const setTab = (next: Tab) =>
    setParams(next === "overview" ? {} : { tab: next }, { replace: true });
  const [toDisconnect, setToDisconnect] = useState<SocialAccount | null>(null);
  const profile = useApi(creatorService.getMine, { immediate: true });

  // Same save path as setup: PUT /creators/{id} with only the changed section.
  const save = useApi(
    (signal, creatorId: string, body: CreatorProfileWrite) =>
      creatorService.update(signal, creatorId, body),
    { onSuccess: () => void profile.execute() },
  );
  const disconnect = useApi(
    (signal, account: SocialAccount) =>
      integrationService.disconnect(signal, account.platform, account.id),
    {
      onSuccess: () => {
        if (toDisconnect) {
          toast.success(
            trans("myProfilePage.accounts.disconnected", {
              platform: platformName(toDisconnect.platform),
            }),
          );
        }
        setToDisconnect(null);
        void profile.execute();
      },
    },
  );

  if (profile.error)
    return <ErrorScreen error={profile.error} onRetry={() => void profile.execute()} />;
  if (profile.isLoading && profile.response === undefined) return <PageLoader />;
  const p = profile.data;
  if (!p) {
    return (
      <ErrorScreen
        title={trans("myProfilePage.noneTitle")}
        message={trans("myProfilePage.noneBody")}
        error={new Error(trans("myProfilePage.noneTitle"))}
      />
    );
  }

  const published = p.status === CreatorProfileStatus.Published;
  const edited = timeAgo(p.updated_at);
  const subtitle = !published
    ? trans("myProfilePage.unpublished", { when: edited })
    : p.is_discoverable
      ? trans("myProfilePage.visible", { when: edited })
      : trans("myProfilePage.hidden", { when: edited });

  const setDiscoverable = (value: boolean) => {
    void save
      .execute(p.id, { setup_step: CreatorSetupStep.Review, profile: { is_discoverable: value } })
      .then((saved) => {
        if (saved)
          toast.success(
            trans(value ? "myProfilePage.discoverableOn" : "myProfilePage.discoverableOff"),
          );
      });
  };
  const publish = () => {
    void save
      .execute(p.id, { setup_step: CreatorSetupStep.Review, publish: true })
      .then((saved) => {
        if (saved) toast.success(trans("myProfilePage.publishedToast"));
      });
  };

  const show = (section: Tab) => tab === "overview" || tab === section;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.stackSmall}>
          <div className={common.rowWrap}>
            <h1 className={common.pageTitle}>{trans("myProfilePage.title")}</h1>
            <Badge className={published ? common.badgeSuccess : common.badgeWarning}>
              {published ? <CheckCircle2 aria-hidden /> : <Circle aria-hidden />}
              {trans(published ? "myProfilePage.published" : "myProfilePage.draft")}
            </Badge>
          </div>
          <p className={common.pageDescription}>{subtitle}</p>
        </div>
        <div className={styles.headerActions}>
          {published ? (
            <label className={styles.discoverable}>
              <Switch
                checked={p.is_discoverable}
                disabled={save.isLoading}
                onCheckedChange={setDiscoverable}
                className={common.successSwitch}
              />
              {trans("myProfilePage.discoverable")}
            </label>
          ) : canPublish(p) ? (
            <Button onClick={publish} disabled={save.isLoading}>
              {save.isLoading ? <Spinner data-icon="inline-start" /> : null}
              {trans("myProfilePage.publish")}
            </Button>
          ) : (
            <Link to={paths.dashboard.creatorSetup.root} className={buttonVariants()}>
              {trans("myProfilePage.publishBelow")}
            </Link>
          )}
          <Link
            to={paths.dashboard.creatorDetail(p.id)}
            className={buttonVariants({ variant: "outline" })}
          >
            <Eye data-icon="inline-start" />
            {trans("myProfilePage.preview")}
          </Link>
        </div>
      </header>

      {save.error ? (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>{save.error.message}</AlertDescription>
        </Alert>
      ) : null}

      <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
        <TabsList>
          {TABS.map((t) => (
            <TabsTrigger key={t} value={t}>
              {trans(`myProfilePage.tabs.${t}`)}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      <div className={styles.columns}>
        <div className={styles.main}>
          {tab !== "accounts" ? (
            <div className={styles.sections}>
              {show("profile") ? <AboutCard p={p} /> : null}
              {show("profile") ? <CreateCard p={p} /> : null}
              {show("rates") ? <RatesCard p={p} /> : null}
              {show("values") ? <ValuesCard p={p} /> : null}
            </div>
          ) : null}
          {show("accounts") ? <AccountsCard p={p} onDisconnect={setToDisconnect} /> : null}
        </div>

        <aside className={styles.rail}>
          <CompletenessCard p={p} />
          <AvailabilityCard p={p} />
        </aside>
      </div>

      <AlertDialog
        open={Boolean(toDisconnect)}
        onOpenChange={(open) => !open && setToDisconnect(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {trans("myProfilePage.accounts.disconnectTitle", {
                platform: toDisconnect ? platformName(toDisconnect.platform) : "",
              })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {trans("myProfilePage.accounts.disconnectBody")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {disconnect.error ? (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{disconnect.error.message}</AlertDescription>
            </Alert>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>
              {trans("myProfilePage.accounts.disconnectCancel")}
            </AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={disconnect.isLoading}
              onClick={(event) => {
                event.preventDefault();
                if (toDisconnect) void disconnect.execute(toDisconnect);
              }}
            >
              {trans("myProfilePage.accounts.disconnectConfirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

// ---- Section summaries -----------------------------------------------------------------

function SectionCard({
  icon: Icon,
  title,
  editTo,
  children,
}: {
  icon: LucideIcon;
  title: string;
  editTo: string;
  children: ReactNode;
}) {
  return (
    <Card className={common.cardCompact}>
      <CardHeader className={styles.cardHead}>
        <CardTitle className={common.cardTitleWithIcon}>
          <Icon className={common.iconMuted} aria-hidden />
          {title}
        </CardTitle>
        <Link to={editTo} className={buttonVariants({ variant: "outline", size: "sm" })}>
          <Pencil data-icon="inline-start" />
          {trans("myProfilePage.edit")}
        </Link>
      </CardHeader>
      <CardContent>
        <dl className={styles.facts}>{children}</dl>
      </CardContent>
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className={styles.factLabel}>{label}</dt>
      <dd className={styles.factValue}>{children}</dd>
    </>
  );
}

function AboutCard({ p }: { p: CreatorProfile }) {
  const travel = TRAVEL_SCOPES.find((t) => t.value === p.travel_scope);
  const where = dotted([p.city, travel ? trans(travel.labelKey) : null]);
  return (
    <SectionCard
      icon={UserRound}
      title={trans("myProfilePage.about.title")}
      editTo={paths.dashboard.creatorSetup.basics}
    >
      <Fact label={trans("myProfilePage.about.name")}>{p.display_name}</Fact>
      <Fact label={trans("myProfilePage.about.headline")}>
        {p.headline ?? trans("myProfilePage.empty")}
      </Fact>
      <Fact label={trans("myProfilePage.about.where")}>
        {where || trans("myProfilePage.empty")}
      </Fact>
      <Fact label={trans("myProfilePage.about.languages")}>
        {joinOr(p.languages.map(languageLabel))}
      </Fact>
    </SectionCard>
  );
}

function CreateCard({ p }: { p: CreatorProfile }) {
  const analysed = p.content_analysis.topics.slice(0, 3);
  const topics = analysed.length
    ? dotted(analysed.map((t) => `${t.label} ${toWholePercent(t.share)}%`))
    : joinOr(p.content_topics.slice(0, 4));
  const platforms = [...new Set(p.social_accounts.map((a) => platformName(a.platform)))];
  return (
    <SectionCard
      icon={Layers}
      title={trans("myProfilePage.create.title")}
      editTo={paths.dashboard.creatorSetup.content}
    >
      <Fact label={trans("myProfilePage.create.categories")}>
        {joinOr(p.categories.map(categoryLabel))}
      </Fact>
      <Fact label={trans("myProfilePage.create.topics")}>{topics}</Fact>
      <Fact label={trans("myProfilePage.create.formats")}>
        {dotted([
          trans("myProfilePage.create.formatsValue", {
            count: p.content_formats.length + p.custom_formats.length,
          }),
          platforms.join(", "),
        ])}
      </Fact>
    </SectionCard>
  );
}

function RatesCard({ p }: { p: CreatorProfile }) {
  const offered = p.rate_card.filter((r) => r.offered && r.rate_amount);
  const groups = new Map<Platform | null, typeof offered>();
  for (const r of offered) groups.set(r.platform, [...(groups.get(r.platform) ?? []), r]);
  const prefs = p.preferences;
  return (
    <SectionCard
      icon={IndianRupee}
      title={trans("myProfilePage.rates.title")}
      editTo={paths.dashboard.creatorSetup.ratesAvailability}
    >
      {groups.size === 0 ? (
        <Fact label={trans("myProfilePage.rates.title")}>
          {trans("myProfilePage.rates.noRates")}
        </Fact>
      ) : null}
      {[...groups.entries()].map(([platform, items]) => (
        <Fact
          key={platform ?? "other"}
          label={platform ? platformName(platform) : trans("myProfilePage.rates.other")}
        >
          {dotted([
            ...items
              .slice(0, 2)
              .map((r) => `${rateLabel(r)} ${formatCurrency(r.rate_amount ?? 0)}`),
            items.length > 2
              ? trans("myProfilePage.rates.more", { count: items.length - 2 })
              : null,
          ])}
        </Fact>
      ))}
      <Fact label={trans("myProfilePage.rates.floor")}>
        {prefs.min_rate_inr
          ? trans("myProfilePage.rates.floorValue", { amount: formatCurrency(prefs.min_rate_inr) })
          : trans("myProfilePage.empty")}
      </Fact>
      <Fact label={trans("myProfilePage.rates.capacity")}>
        {dotted([
          prefs.max_campaigns_month
            ? trans("myProfilePage.rates.capacityValue", { count: prefs.max_campaigns_month })
            : null,
          prefs.responds_within_hours
            ? trans("myProfilePage.rates.replies", { hours: prefs.responds_within_hours })
            : null,
        ]) || trans("myProfilePage.empty")}
      </Fact>
    </SectionCard>
  );
}

function ValuesCard({ p }: { p: CreatorProfile }) {
  const prefs = p.preferences;
  return (
    <SectionCard
      icon={ShieldCheck}
      title={trans("myProfilePage.values.title")}
      editTo={paths.dashboard.creatorSetup.values}
    >
      <Fact label={trans("myProfilePage.values.ruledOut")}>
        {joinOr(prefs.excluded_categories.map(exclusionLabel))}
      </Fact>
      <Fact label={trans("myProfilePage.values.works")}>
        {joinOr(prefs.collaboration_types.map(collaborationLabel))}
      </Fact>
      <Fact label={trans("myProfilePage.values.standsFor")}>
        {prefs.values_statement ? (
          <q className={styles.quote}>{prefs.values_statement}</q>
        ) : (
          trans("myProfilePage.empty")
        )}
      </Fact>
    </SectionCard>
  );
}

// ---- Connected accounts ----------------------------------------------------------------

function AccountsCard({
  p,
  onDisconnect,
}: {
  p: CreatorProfile;
  onDisconnect: (account: SocialAccount) => void;
}) {
  const now = Date.now();
  const missing = CREATOR_PLATFORMS.filter(
    (platform) => !p.social_accounts.some((a) => a.platform === platform),
  );
  return (
    <Card className={styles.accountsCard}>
      <CardHeader className={styles.accountsHead}>
        <CardTitle className={common.cardTitle}>{trans("myProfilePage.accounts.title")}</CardTitle>
        <CardDescription>{trans("myProfilePage.accounts.body")}</CardDescription>
      </CardHeader>
      <ul className={styles.accounts}>
        {p.social_accounts.map((a) => (
          <AccountRow key={a.id} account={a} now={now} onDisconnect={() => onDisconnect(a)} />
        ))}
        {missing.map((platform) => (
          <li key={platform} className={styles.account}>
            <div className={styles.accountLine}>
              <PlatformIcon platform={platform} variant="tile" />
              <div className={common.textColumn}>
                <span className={common.rowWrap}>
                  <span className={styles.accountName}>{platformName(platform)}</span>
                  <Badge variant="secondary">{trans("myProfilePage.accounts.notConnected")}</Badge>
                </span>
                <span className={common.hint}>{trans("myProfilePage.accounts.optional")}</span>
              </div>
              <Link
                to={paths.dashboard.creatorSetup.connect(platform)}
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                <Plug data-icon="inline-start" />
                {trans("myProfilePage.accounts.connect", { platform: platformName(platform) })}
              </Link>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function AccountRow({
  account: a,
  now,
  onDisconnect,
}: {
  account: SocialAccount;
  now: number;
  onDisconnect: () => void;
}) {
  const health = accountHealth(a, now);
  const name = platformName(a.platform);
  const synced = a.last_synced_at
    ? trans("myProfilePage.accounts.synced", { when: timeAgo(a.last_synced_at) })
    : trans("myProfilePage.accounts.neverSynced");
  const syncedDate = a.last_synced_at
    ? new Date(a.last_synced_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })
    : "—";
  const daysLeft = a.token_expires_at
    ? Math.max(0, Math.ceil((Date.parse(a.token_expires_at) - now) / DAY_MS))
    : 0;
  const line = dotted([
    `@${a.handle}`,
    accountTypeLabel(a.account_type),
    audienceText(a.platform, a.metrics?.followers ?? null),
    synced,
  ]);

  return (
    <li className={styles.account}>
      <div className={styles.accountLine}>
        <PlatformIcon platform={a.platform} variant="tile" />
        <div className={common.textColumn}>
          <span className={common.rowWrap}>
            <span className={styles.accountName}>{name}</span>
            <StatusBadge account={a} health={health} />
            {health === "expiring" ? (
              <Badge className={common.badgeWarning}>
                <Clock aria-hidden />
                {daysLeft > 0
                  ? trans("myProfilePage.accounts.endsIn", { days: daysLeft })
                  : trans("myProfilePage.accounts.endsToday")}
              </Badge>
            ) : null}
          </span>
          <span className={common.hint}>{line}</span>
        </div>
        <div className={styles.accountActions}>
          <Link
            to={paths.dashboard.creatorSetup.connect(a.platform)}
            className={buttonVariants({
              variant: health === "ok" ? "outline" : "default",
              size: "sm",
            })}
          >
            <RefreshCw data-icon="inline-start" />
            {trans(
              health === "ok"
                ? "myProfilePage.accounts.syncNow"
                : "myProfilePage.accounts.reconnect",
            )}
          </Link>
          <Button variant="ghost" size="sm" className={styles.disconnect} onClick={onDisconnect}>
            <Unplug data-icon="inline-start" />
            {trans("myProfilePage.accounts.disconnect")}
          </Button>
        </div>
      </div>

      {health !== "ok" ? (
        <Alert
          variant={health === "expiring" ? "default" : "destructive"}
          className={mergeClassProp(health === "expiring" && styles.noteWarning)}
        >
          <CircleAlert aria-hidden />
          <AlertDescription>
            {health === "expiring"
              ? trans("myProfilePage.accounts.expiringNote", {
                  platform: name,
                  date: formatDate(a.token_expires_at),
                  synced: syncedDate,
                })
              : health === "expired"
                ? trans("myProfilePage.accounts.expiredNote", {
                    platform: name,
                    synced: syncedDate,
                  })
                : trans("myProfilePage.accounts.failedNote", { platform: name })}
          </AlertDescription>
        </Alert>
      ) : null}

      {a.permissions.length ? (
        <div className={styles.permissions}>
          <span className={common.hint}>{trans("myProfilePage.accounts.permissions")}</span>
          {a.permissions.map((permission) => (
            <Badge key={permission} variant="outline">
              <Check aria-hidden />
              {permissionLabel(permission)}
            </Badge>
          ))}
        </div>
      ) : null}
    </li>
  );
}

function StatusBadge({ account, health }: { account: SocialAccount; health: Health }) {
  if (health === "expired")
    return (
      <Badge className={common.badgeDestructive}>{trans("myProfilePage.accounts.expired")}</Badge>
    );
  if (health === "failed")
    return (
      <Badge className={common.badgeDestructive}>{trans("myProfilePage.accounts.failed")}</Badge>
    );
  if (account.status === SocialAccountStatus.Syncing)
    return <Badge variant="secondary">{trans("myProfilePage.accounts.syncing")}</Badge>;
  if (account.verified_by_oauth)
    return (
      <Badge className={common.badgeSuccess}>
        <CheckCircle2 aria-hidden />
        {trans("myProfilePage.accounts.verified")}
      </Badge>
    );
  return <Badge variant="secondary">{trans("myProfilePage.accounts.public")}</Badge>;
}

// ---- Right rail ------------------------------------------------------------------------

function CompletenessCard({ p }: { p: CreatorProfile }) {
  const score = p.completeness.score;
  const published = p.status === CreatorProfileStatus.Published;
  const allDone = p.completeness.sections.every((s) => s.status === SectionStatus.Done);
  const note = !published
    ? trans("myProfilePage.completeness.notPublished", {
        threshold: `${toWholePercent(p.completeness.publish_threshold)}%`,
      })
    : allDone
      ? trans("myProfilePage.completeness.done")
      : trans("myProfilePage.completeness.publishedPartly");
  return (
    <Card className={common.cardCompact}>
      <CardContent className={common.stack}>
        <div className={common.rowBetween}>
          <span className={styles.railTitle}>{trans("myProfilePage.completeness.title")}</span>
          <span className={styles.score}>{toWholePercent(score)}%</span>
        </div>
        <CompletenessBar
          score={score}
          threshold={p.completeness.publish_threshold}
          label={trans("myProfilePage.completeness.title")}
        />
        <span className={common.hint}>{note}</span>
        <ul className={styles.sectionList}>
          {SETUP_SECTIONS.map(({ section, titleKey }) => {
            const status =
              p.completeness.sections.find((s) => s.section === section)?.status ??
              SectionStatus.NotStarted;
            const done = status === SectionStatus.Done;
            return (
              <li key={section}>
                <Link to={SECTION_EDIT[section]} className={styles.sectionRow}>
                  {done ? (
                    <CheckCircle2 className={common.iconSuccess} aria-hidden />
                  ) : (
                    <Circle className={common.iconMuted} aria-hidden />
                  )}
                  <span className={common.textColumn}>
                    <span className={styles.sectionName}>{trans(titleKey)}</span>
                    <span className={styles.sectionHint}>{sectionHint(p, section)}</span>
                  </span>
                  <Badge className={done ? common.badgeSuccess : common.badgeWarning}>
                    {trans(SECTION_STATUS_KEY[status])}
                  </Badge>
                </Link>
              </li>
            );
          })}
        </ul>
      </CardContent>
    </Card>
  );
}

function AvailabilityCard({ p }: { p: CreatorProfile }) {
  const today = new Date().toISOString().slice(0, 10);
  const blocks = p.availability
    .filter((r) => r.status === AvailabilityStatus.Unavailable && r.end_date >= today)
    .sort((a, b) => a.start_date.localeCompare(b.start_date));
  const blockedNow = blocks.some((r) => r.start_date <= today);
  const next = blocks.find((r) => r.start_date > today);
  const paused = p.preferences.is_paused;
  return (
    <Card className={common.cardCompact}>
      <CardHeader className={styles.cardHead}>
        <CardTitle className={common.cardTitleWithIcon}>
          <CalendarDays className={common.iconMuted} aria-hidden />
          {trans("myProfilePage.availability.title")}
        </CardTitle>
        <Link
          to={paths.dashboard.myAvailability}
          className={buttonVariants({ variant: "outline", size: "sm" })}
        >
          <Pencil data-icon="inline-start" />
          {trans("myProfilePage.edit")}
        </Link>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        <span className={common.rowWrap}>
          <Badge className={paused || blockedNow ? common.badgeWarning : common.badgeSuccess}>
            {trans(
              paused
                ? "myProfilePage.availability.paused"
                : blockedNow
                  ? "myProfilePage.availability.blockedNow"
                  : "myProfilePage.availability.openNow",
            )}
          </Badge>
          <span className={styles.availabilityLine}>
            {next
              ? trans("myProfilePage.availability.nextBlock", {
                  dates: `${formatShortDate(next.start_date)} – ${formatShortDate(next.end_date)}`,
                })
              : blocks.length
                ? null
                : trans("myProfilePage.availability.nothingBlocked")}
          </span>
        </span>
        <p className={common.hint}>{trans("myProfilePage.availability.hint")}</p>
      </CardContent>
    </Card>
  );
}

export { MyProfilePage as Component };
