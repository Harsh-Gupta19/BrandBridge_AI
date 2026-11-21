import {
  Archive,
  ArrowLeft,
  Ban,
  CalendarX,
  Clapperboard,
  Eye,
  EyeOff,
  Languages,
  ListFilter,
  ListOrdered,
  type LucideIcon,
  MapPin,
  MonitorSmartphone,
  Pencil,
  Swords,
  UserRoundX,
  Users,
  Wallet,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "./Breadcrumb";
import styles from "./ExcludedCreatorsPage.module.scss";
import { compactNumber, initials } from "./format";

const PAGE = 8;
/** A creator who blocked the brand is counted, never named. */
const UNNAMED_RULE = "CREATOR_BLOCK";

const RULES: Record<string, { label: TranslationKey; change: TranslationKey; icon: LucideIcon }> = {
  GEOGRAPHY: {
    label: "discovery.rules.GEOGRAPHY",
    change: "discovery.excluded.changes.GEOGRAPHY",
    icon: MapPin,
  },
  PLATFORM: {
    label: "discovery.rules.PLATFORM",
    change: "discovery.excluded.changes.PLATFORM",
    icon: MonitorSmartphone,
  },
  CONTENT_TYPE: {
    label: "discovery.rules.CONTENT_TYPE",
    change: "discovery.excluded.changes.CONTENT_TYPE",
    icon: Clapperboard,
  },
  FOLLOWERS: {
    label: "discovery.rules.FOLLOWERS",
    change: "discovery.excluded.changes.FOLLOWERS",
    icon: Users,
  },
  LANGUAGE: {
    label: "discovery.rules.LANGUAGE",
    change: "discovery.excluded.changes.LANGUAGE",
    icon: Languages,
  },
  BUDGET: {
    label: "discovery.rules.BUDGET",
    change: "discovery.excluded.changes.BUDGET",
    icon: Wallet,
  },
  CREATOR_BLOCK: {
    label: "discovery.rules.CREATOR_BLOCK",
    change: "discovery.excluded.changes.CREATOR_BLOCK",
    icon: Ban,
  },
  AVAILABILITY: {
    label: "discovery.rules.AVAILABILITY",
    change: "discovery.excluded.changes.AVAILABILITY",
    icon: CalendarX,
  },
  COMPETITOR: {
    label: "discovery.rules.COMPETITOR",
    change: "discovery.excluded.changes.COMPETITOR",
    icon: Swords,
  },
};

function ruleLabel(code: string) {
  return RULES[code] ? trans(RULES[code].label) : code.replace(/_/g, " ").toLowerCase();
}

// E03 · Creators left out: the rules that removed them, grouped, with what would change it.
export function ExcludedCreatorsPage() {
  const { id = "" } = useParams();
  const [picked, setPicked] = useState<string | null | undefined>(undefined);
  const [shown, setShown] = useState(PAGE);
  const campaign = useApi((signal) => campaignService.get(signal, id), { immediate: true });
  const left = useApi((signal) => recommendationService.exclusions(signal, id), {
    immediate: true,
  });

  const data = left.data;
  const counts = useMemo(
    () => Object.entries(data?.counts ?? {}).sort(([, a], [, b]) => b - a),
    [data],
  );
  // Until the brand picks one, the rule that removed the most creators is open.
  const rule =
    picked === undefined ? (counts.find(([code]) => code !== UNNAMED_RULE)?.[0] ?? null) : picked;
  const rows = useMemo(
    () =>
      (data?.items ?? []).filter((i) => i.rule_code === rule && i.rule_code !== UNNAMED_RULE),
    [data, rule],
  );

  if (left.error) return <ErrorScreen error={left.error} onRetry={() => void left.execute()} />;
  if (!data) return <PageLoader />;
  const maxCount = counts[0]?.[1] ?? 1;
  const reasons = counts.reduce((sum, [, n]) => sum + n, 0);
  const passed = Math.max(0, data.in_reach - data.excluded);
  const share = data.in_reach ? Math.round((data.excluded / data.in_reach) * 100) : 0;
  const ruleCount = rule ? (data.counts[rule] ?? rows.length) : 0;
  const RuleIcon = rule ? (RULES[rule]?.icon ?? ListFilter) : ListFilter;

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[
          { label: trans("nav.campaigns"), to: paths.dashboard.campaigns },
          { label: campaign.data?.title ?? "…", to: paths.dashboard.campaignDetail(id) },
          { label: trans("discovery.list.crumb"), to: paths.dashboard.campaignRecommendations(id) },
          { label: trans("discovery.excluded.crumb") },
        ]}
      />
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>
            {trans("discovery.excluded.title", { count: data.excluded.toLocaleString("en-IN") })}
          </h1>
          <p className={common.pageDescription}>{trans("discovery.excluded.description")}</p>
        </div>
        <div className={common.rowWrap}>
          <Link
            to={paths.dashboard.newCampaign.review(id)}
            className={buttonVariants({ variant: "outline" })}
          >
            <Pencil data-icon="inline-start" />
            {trans("discovery.excluded.editRequirements")}
          </Link>
          <Link
            to={paths.dashboard.campaignRecommendations(id)}
            className={buttonVariants({ variant: "secondary" })}
          >
            <ArrowLeft data-icon="inline-start" />
            {trans("discovery.excluded.backToList")}
          </Link>
        </div>
      </header>

      <div className={styles.stats}>
        <Stat
          icon={Users}
          label={trans("discovery.excluded.stats.reach")}
          value={data.in_reach}
          hint={trans("discovery.excluded.stats.reachHint")}
        />
        <Stat
          icon={UserRoundX}
          label={trans("discovery.excluded.stats.leftOut")}
          value={data.excluded}
          hint={trans("discovery.excluded.stats.leftOutHint", { share })}
        />
        <Stat
          icon={ListFilter}
          label={trans("discovery.excluded.stats.reasons")}
          value={reasons}
          hint={trans("discovery.excluded.stats.reasonsHint")}
        />
        <Stat
          icon={ListOrdered}
          label={trans("discovery.excluded.stats.ranked")}
          value={data.ranked}
          hint={trans("discovery.excluded.stats.rankedHint", {
            passed: passed.toLocaleString("en-IN"),
            ranked: data.ranked,
          })}
        />
      </div>

      <div className={styles.columns}>
        <div className={styles.main}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {counts.length
                  ? trans("discovery.excluded.byRule")
                  : trans("discovery.excluded.noneTitle")}
              </CardTitle>
              <CardDescription>
                {counts.length
                  ? trans("discovery.excluded.byRuleBody", {
                      reasons: reasons.toLocaleString("en-IN"),
                      creators: (data.excluded + data.review).toLocaleString("en-IN"),
                    })
                  : trans("discovery.excluded.empty")}
              </CardDescription>
            </CardHeader>
            {counts.length ? (
              <CardContent>
                <div className={styles.ruleHead}>
                  <span>{trans("discovery.excluded.columns.rule")}</span>
                  <span>{trans("discovery.excluded.columns.creators")}</span>
                  <span>{trans("discovery.excluded.columns.change")}</span>
                  <span />
                </div>
                {counts.map(([code, n]) => {
                  const Icon = RULES[code]?.icon ?? ListFilter;
                  const open = rule === code;
                  return (
                    <div
                      key={code}
                      className={mergeClassProp(styles.ruleRow, open && styles.ruleRowOpen)}
                    >
                      <span className={styles.ruleName}>
                        <Icon className={common.iconMuted} aria-hidden />
                        {ruleLabel(code)}
                      </span>
                      <span className={styles.ruleCount}>
                        <span className={common.numeric}>{n.toLocaleString("en-IN")}</span>
                        <span className={styles.ruleBar} aria-hidden>
                          <span
                            className={styles.ruleFill}
                            style={{ width: `${Math.max(2, Math.round((n / maxCount) * 100))}%` }}
                          />
                        </span>
                      </span>
                      <span className={common.mutedText}>
                        {RULES[code] ? trans(RULES[code].change) : "—"}
                      </span>
                      {code === UNNAMED_RULE ? (
                        <span />
                      ) : (
                        <Button
                          type="button"
                          size="sm"
                          variant={open ? "secondary" : "outline"}
                          aria-expanded={open}
                          onClick={() => {
                            setPicked(open ? null : code);
                            setShown(PAGE);
                          }}
                        >
                          {open ? trans("discovery.excluded.close") : trans("discovery.excluded.open")}
                        </Button>
                      )}
                    </div>
                  );
                })}
              </CardContent>
            ) : null}
          </Card>

          {rule ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <RuleIcon className={common.iconMuted} aria-hidden />
                  {trans("discovery.excluded.ruleTitle", {
                    rule: ruleLabel(rule),
                    count: ruleCount.toLocaleString("en-IN"),
                  })}
                </CardTitle>
                <CardDescription>{trans("discovery.excluded.ruleBodyAny")}</CardDescription>
              </CardHeader>
              <CardContent className={common.stack}>
                <div>
                  <div className={styles.creatorHead}>
                    <span>{trans("discovery.excluded.columns.creator")}</span>
                    <span>{trans("discovery.excluded.columns.creates")}</span>
                    <span className={styles.right}>
                      {trans("discovery.excluded.columns.followers")}
                    </span>
                    <span>{trans("discovery.excluded.columns.reason")}</span>
                  </div>
                  <ul className={styles.creators}>
                    {rows.slice(0, shown).map((item) => (
                      <li
                        key={`${item.creator_id}-${item.rule_code}`}
                        className={styles.creatorRow}
                      >
                        <span className={styles.creator}>
                          <span className={styles.avatar} aria-hidden>
                            {initials(item.display_name || "?")}
                          </span>
                          <span className={common.textColumn}>
                            {item.display_name ? (
                              <Link
                                to={paths.dashboard.creatorDetailFor(item.creator_id, id)}
                                className={styles.name}
                              >
                                {item.display_name}
                              </Link>
                            ) : (
                              <span className={styles.name}>
                                {trans("discovery.excluded.unnamed")}
                              </span>
                            )}
                            {item.city ? <span className={common.hint}>{item.city}</span> : null}
                          </span>
                          {item.review ? (
                            <Badge className={common.badgeWarning}>
                              {trans("discovery.status.review")}
                            </Badge>
                          ) : null}
                        </span>
                        <span>{item.languages.map((l) => l.toUpperCase()).join(", ") || "—"}</span>
                        <span className={mergeClassProp(common.numeric, styles.right)}>
                          {item.followers !== null ? compactNumber(item.followers) : "—"}
                        </span>
                        <span className={common.mutedText}>{item.detail}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                {rows.length > shown ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className={styles.more}
                    onClick={() => setShown((s) => s + PAGE)}
                  >
                    {trans("discovery.excluded.showMore", {
                      count: Math.min(PAGE, rows.length - shown),
                    })}
                  </Button>
                ) : rows.length < ruleCount ? (
                  <p className={common.hint}>
                    {trans("discovery.excluded.capped", {
                      shown: rows.length,
                      count: ruleCount.toLocaleString("en-IN"),
                    })}
                  </p>
                ) : null}
                <p className={common.hint}>{trans("discovery.excluded.searchAgainNote")}</p>
              </CardContent>
            </Card>
          ) : null}
        </div>

        <aside className={styles.side}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Eye className={common.iconMuted} aria-hidden />
                {trans("discovery.excluded.whyTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <dl className={styles.why}>
                <Why
                  label={trans("discovery.excluded.forYou")}
                  text={trans("discovery.excluded.whyYou")}
                />
                <Why
                  label={trans("discovery.excluded.forThem")}
                  text={trans("discovery.excluded.whyThem")}
                />
                <Why
                  label={trans("discovery.excluded.forUs")}
                  text={trans("discovery.excluded.whyUs")}
                />
              </dl>
            </CardContent>
          </Card>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Archive className={common.iconMuted} aria-hidden />
                {trans("discovery.excluded.keepTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <p className={common.mutedText}>{trans("discovery.excluded.keepBody")}</p>
              <p className={common.hint}>{trans("discovery.excluded.keepNote")}</p>
            </CardContent>
          </Card>
          <Alert className={common.calloutMuted}>
            <EyeOff aria-hidden />
            <AlertTitle>{trans("discovery.excluded.namesTitle")}</AlertTitle>
            <AlertDescription>{trans("discovery.excluded.namesBody")}</AlertDescription>
          </Alert>
        </aside>
      </div>
    </section>
  );
}

function Stat({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: LucideIcon;
  label: string;
  value: number;
  hint: string;
}) {
  return (
    <div className={styles.stat}>
      <span className={styles.statLabel}>
        <Icon className={common.iconMuted} aria-hidden />
        {label}
      </span>
      <span className={styles.statValue}>{value.toLocaleString("en-IN")}</span>
      <span className={common.hint}>{hint}</span>
    </div>
  );
}

function Why({ label, text }: { label: string; text: string }) {
  return (
    <div className={styles.whyRow}>
      <dt className={common.eyebrow}>{label}</dt>
      <dd className={styles.whyText}>{text}</dd>
    </div>
  );
}

export { ExcludedCreatorsPage as Component };
