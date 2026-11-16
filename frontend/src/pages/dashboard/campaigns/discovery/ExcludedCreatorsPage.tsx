import { ArrowLeft, Eye, EyeOff, Pencil, Save } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "./Breadcrumb";
import styles from "./ExcludedCreatorsPage.module.scss";
import { compactNumber, initials } from "./format";

const PAGE = 8;

function ruleLabel(code: string) {
  return trans(`discovery.rules.${code}` as never) || code;
}

// E03 · Creators left out: the rules that removed them, grouped, with what would change it.
export function ExcludedCreatorsPage() {
  const { id = "" } = useParams();
  const [rule, setRule] = useState<string | null>(null);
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
  const maxCount = counts[0]?.[1] ?? 1;
  const rows = useMemo(
    () => (data?.items ?? []).filter((i) => rule === null || i.rule_code === rule),
    [data, rule],
  );

  if (left.error) return <ErrorScreen error={left.error} onRetry={() => void left.execute()} />;
  if (!data) return <PageLoader />;
  const passed = Math.max(0, data.in_reach - data.excluded);
  const share = data.in_reach ? Math.round((data.excluded / data.in_reach) * 100) : 0;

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
            {trans("discovery.excluded.title", { count: data.excluded })}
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
            className={buttonVariants({ variant: "outline" })}
          >
            <ArrowLeft data-icon="inline-start" />
            {trans("discovery.excluded.backToList")}
          </Link>
        </div>
      </header>

      <div className={styles.stats}>
        <Stat
          label={trans("discovery.excluded.stats.reach")}
          value={data.in_reach}
          hint={trans("discovery.excluded.stats.reachHint")}
        />
        <Stat
          label={trans("discovery.excluded.stats.leftOut")}
          value={data.excluded}
          hint={trans("discovery.excluded.stats.leftOutHint", { share })}
        />
        <Stat
          label={trans("discovery.excluded.stats.reasons")}
          value={data.items.length}
          hint={trans("discovery.excluded.stats.reasonsHint")}
        />
        <Stat
          label={trans("discovery.excluded.stats.ranked")}
          value={data.ranked}
          hint={trans("discovery.excluded.stats.rankedHint", { passed })}
        />
      </div>

      <div className={styles.columns}>
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("discovery.excluded.byRule")}
              </CardTitle>
              <CardDescription>
                {trans("discovery.excluded.byRuleBody", {
                  reasons: data.items.length,
                  creators: data.excluded + data.review,
                })}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className={styles.ruleHead}>
                <span>{trans("discovery.excluded.columns.rule")}</span>
                <span>{trans("discovery.excluded.columns.creators")}</span>
                <span>{trans("discovery.excluded.columns.change")}</span>
                <span />
              </div>
              {counts.map(([code, n]) => (
                <div
                  key={code}
                  className={mergeClassProp(styles.ruleRow, rule === code && styles.ruleRowOpen)}
                >
                  <span className={styles.ruleName}>{ruleLabel(code)}</span>
                  <span className={styles.ruleCount}>
                    <span className={common.numeric}>{n}</span>
                    <span className={styles.ruleBar} aria-hidden>
                      <span
                        className={styles.ruleFill}
                        style={{ width: `${Math.round((n / maxCount) * 100)}%` }}
                      />
                    </span>
                  </span>
                  <span className={common.hint}>
                    {trans(`discovery.excluded.changes.${code}` as never) || "—"}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant={rule === code ? "default" : "outline"}
                    onClick={() => {
                      setRule(rule === code ? null : code);
                      setShown(PAGE);
                    }}
                  >
                    {trans("discovery.excluded.open")}
                  </Button>
                </div>
              ))}
              {!counts.length ? (
                <p className={common.hint}>{trans("discovery.excluded.empty")}</p>
              ) : null}
            </CardContent>
          </Card>

          {rule ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("discovery.excluded.ruleTitle", {
                    rule: ruleLabel(rule),
                    count: data.counts[rule] ?? rows.length,
                  })}
                </CardTitle>
                <CardDescription>{trans("discovery.excluded.ruleBody")}</CardDescription>
              </CardHeader>
              <CardContent>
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
                    <li key={`${item.creator_id}-${item.rule_code}`} className={styles.creatorRow}>
                      <span className={styles.creator}>
                        <span className={styles.avatar}>{initials(item.display_name || "?")}</span>
                        <span className={common.textColumn}>
                          <Link
                            to={paths.dashboard.creatorDetailFor(item.creator_id, id)}
                            className={styles.name}
                          >
                            {item.display_name || item.creator_id}
                          </Link>
                          <span className={common.hint}>{item.city ?? ""}</span>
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
                      <span className={common.hint}>{item.detail}</span>
                    </li>
                  ))}
                </ul>
                {rows.length > shown ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setShown((s) => s + PAGE)}
                  >
                    {trans("discovery.excluded.showMore", {
                      count: Math.min(PAGE, rows.length - shown),
                    })}
                  </Button>
                ) : null}
              </CardContent>
            </Card>
          ) : null}
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Eye className={common.iconMuted} aria-hidden />
                {trans("discovery.excluded.whyTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <dl className={styles.why}>
                <Why label="For you" text={trans("discovery.excluded.whyYou")} />
                <Why label="For them" text={trans("discovery.excluded.whyThem")} />
                <Why label="For us" text={trans("discovery.excluded.whyUs")} />
              </dl>
            </CardContent>
          </Card>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Save className={common.iconMuted} aria-hidden />
                {trans("discovery.excluded.keepTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className={common.hint}>{trans("discovery.excluded.keepBody")}</p>
            </CardContent>
          </Card>
          <div className={common.calloutMuted}>
            <p className={styles.noteTitle}>
              <EyeOff className={common.iconMuted} aria-hidden />
              {trans("discovery.excluded.namesTitle")}
            </p>
            <p className={common.hint}>{trans("discovery.excluded.namesBody")}</p>
          </div>
        </aside>
      </div>
    </section>
  );
}

function Stat({ label, value, hint }: { label: string; value: number; hint: string }) {
  return (
    <div className={styles.stat}>
      <span className={common.eyebrow}>{label}</span>
      <span className={styles.statValue}>{value.toLocaleString()}</span>
      <span className={common.hint}>{hint}</span>
    </div>
  );
}

function Why({ label, text }: { label: string; text: string }) {
  return (
    <div className={styles.whyRow}>
      <dt className={common.eyebrow}>{label}</dt>
      <dd className={common.hint}>{text}</dd>
    </div>
  );
}

export { ExcludedCreatorsPage as Component };
