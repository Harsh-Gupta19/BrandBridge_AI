import { ArrowLeft, Archive, Eye, EyeOff, ListOrdered, Pencil, Rows3, UserX, Users } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Crumbs, InitialsAvatar } from "@/features/matching/MatchParts";
import { ruleName, shortDate, toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CampaignExclusionsPage.module.scss";

/** E03 Discover · Creators left out (v9): the stored exclusions by rule, what one change would
 * recover (from the API's suggestions) and the creators behind a rule. */
export function CampaignExclusionsPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const rule = params.get("rule") ?? undefined;
  const outcome = (params.get("outcome") as "FAIL" | "REVIEW" | null) ?? undefined;
  const page = useApi(matchingService.exclusions);
  const list = useApi(matchingService.recommendations);
  const suggestions = useApi(matchingService.exclusionSuggestions);
  const loadSuggestions = suggestions.execute;
  const { execute } = page;
  const loadList = list.execute;
  useEffect(() => {
    void execute(id, { rule, outcome });
  }, [execute, id, rule, outcome]);
  useEffect(() => {
    void loadList(id, { limit: 1 });
  }, [loadList, id]);
  // The suggestions are slow to compute: they fill in after the page has rendered.
  useEffect(() => {
    void loadSuggestions(id);
  }, [loadSuggestions, id]);

  if (page.error) return <ErrorScreen error={page.error} onRetry={() => void execute(id, {})} />;
  if (!page.data || !list.data) return <PageLoader />;
  const data = page.data;
  const totals = list.data.totals;
  const ranked = totals.eligible + totals.review;
  const reach = ranked + totals.excluded;
  const rules = Object.entries(data.counts).sort((a, b) => (b[1].FAIL ?? 0) - (a[1].FAIL ?? 0));
  const reasons = rules.reduce((sum, [, c]) => sum + (c.FAIL ?? 0), 0);
  const widest = Math.max(1, ...rules.map(([, c]) => c.FAIL ?? 0));
  const suggestionFor = (code: string) => suggestions.data?.suggestions.find((s) => s.rule === code) ?? null;
  const suggestionCell = (code: string) => {
    const found = suggestionFor(code);
    if (found) return found.change;
    if (suggestions.error) return trans("matching.exclusions.suggestionsUnavailable");
    if (!suggestions.data) return trans("matching.exclusions.suggestionsLoading");
    return "—";
  };
  const pick = (nextRule?: string, nextOutcome?: string) => {
    const next = new URLSearchParams();
    if (nextRule) next.set("rule", nextRule);
    if (nextOutcome) next.set("outcome", nextOutcome);
    setParams(next);
  };
  const stats = [
    { icon: Users, label: trans("matching.exclusions.statReach"), value: reach, hint: trans("matching.exclusions.statReachHint") },
    {
      icon: UserX,
      label: trans("matching.exclusions.statLeftOut"),
      value: totals.excluded,
      hint: trans("matching.exclusions.statLeftOutHint", { pct: reach ? Math.round((totals.excluded / reach) * 100) : 0 }),
    },
    { icon: Rows3, label: trans("matching.exclusions.statReasons"), value: reasons, hint: trans("matching.exclusions.statReasonsHint") },
    { icon: ListOrdered, label: trans("matching.exclusions.statRanked"), value: ranked, hint: trans("matching.exclusions.statRankedHint") },
  ];

  return (
    <div className={styles.root}>
      <Crumbs
        items={[
          { label: trans("matching.discover.crumbCampaigns"), to: paths.dashboard.campaigns },
          { label: list.data.campaign?.title ?? "—", to: paths.dashboard.campaignDetail(id) },
          { label: trans("matching.discover.crumbDiscover"), to: paths.dashboard.campaignRecommendations(id) },
          { label: trans("matching.discover.crumbLeftOut") },
        ]}
      />
      <header className={styles.header}>
        <div className={common.stackTight}>
          <h1 className={common.pageTitle}>{trans("matching.exclusions.heading", { count: totals.excluded })}</h1>
          <p className={common.pageDescription}>
            {trans("matching.exclusions.subtitle", { date: shortDate(list.data.campaign?.confirmed_at) })}
          </p>
        </div>
        <div className={common.rowWrap}>
          <Link to={paths.dashboard.newCampaign.review(id)} className={buttonVariants({ variant: "outline" })}>
            <Pencil aria-hidden />
            {trans("matching.exclusions.editRequirements")}
          </Link>
          <Link to={paths.dashboard.campaignRecommendations(id)} className={buttonVariants({ variant: "secondary" })}>
            <ArrowLeft aria-hidden />
            {trans("matching.exclusions.backToRanked")}
          </Link>
        </div>
      </header>

      <div className={styles.stats}>
        {stats.map((stat) => (
          <Card key={stat.label}>
            <CardContent className={styles.stat}>
              <p className={styles.statLabel}>
                <stat.icon aria-hidden className={common.iconSmall} />
                {stat.label}
              </p>
              <p className={styles.statValue}>{stat.value}</p>
              <p className={common.hint}>{stat.hint}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className={styles.layout}>
        <div className={styles.main}>
          <Card>
            <CardHeader>
              <CardTitle>{trans("matching.exclusions.counts")}</CardTitle>
              <CardDescription>
                {trans("matching.exclusions.byRuleHint", { reasons, count: totals.excluded })}
              </CardDescription>
            </CardHeader>
            <CardContent className={styles.tableWrap}>
              {rules.length === 0 ? (
                <p className={common.hint}>{trans("matching.exclusions.empty")}</p>
              ) : (
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>{trans("matching.exclusions.rule")}</th>
                      <th>{trans("matching.exclusions.colCreators")}</th>
                      <th>{trans("matching.exclusions.colFlagged")}</th>
                      <th>{trans("matching.exclusions.colChange")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map(([code, counts]) => {
                      const fails = counts.FAIL ?? 0;
                      const current = rule === code;
                      return (
                        <tr key={code} className={mergeClassProp(current && styles.current)}>
                          <td className={styles.ruleCell}>{ruleName(code)}</td>
                          <td>
                            <span className={styles.countCell}>
                              <span className={styles.countValue}>{fails}</span>
                              <span className={styles.track}>
                                <span className={styles.fill} style={{ width: `${Math.round((fails / widest) * 100)}%` }} />
                              </span>
                            </span>
                          </td>
                          <td className={styles.countValue}>{counts.REVIEW ?? 0}</td>
                          <td className={common.mutedText}>
                            {suggestionCell(code)}
                          </td>
                          <td className={styles.actionCell}>
                            {current ? (
                              <Badge variant="outline" className={common.badgeWarning}>
                                {trans("matching.exclusions.shown")}
                              </Badge>
                            ) : (
                              <Button size="sm" variant="outline" onClick={() => pick(code, "FAIL")}>
                                {trans("matching.exclusions.show")}
                              </Button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>
                {rule
                  ? trans("matching.exclusions.listTitle", { rule: ruleName(rule), count: data.total })
                  : trans("matching.exclusions.listTitleAll")}
              </CardTitle>
              <CardDescription className={common.rowWrap}>
                {trans("matching.exclusions.listHint")}
                {(rule || outcome) && (
                  <button type="button" className={common.link} onClick={() => pick()}>
                    {trans("matching.exclusions.ruleAll")}
                  </button>
                )}
              </CardDescription>
            </CardHeader>
            <CardContent className={styles.tableWrap}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th>{trans("matching.exclusions.colCreator")}</th>
                    <th>{trans("matching.exclusions.colDetail")}</th>
                    <th>{trans("matching.exclusions.colOutcome")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((item) => (
                    <tr key={`${item.creator_id}-${item.rule}-${item.outcome}`}>
                      <td>
                        <span className={styles.person}>
                          <InitialsAvatar name={item.creator_name} tone={toneOf(item.creator_id)} />
                          <Link to={paths.dashboard.campaignCreator(id, item.creator_id)} className={styles.personName}>
                            {item.creator_name ?? item.creator_id}
                          </Link>
                        </span>
                      </td>
                      <td className={common.mutedText}>
                        {!rule && <strong>{ruleName(item.rule)}: </strong>}
                        {item.detail}
                      </td>
                      <td>
                        <Badge variant="outline" className={item.outcome === "FAIL" ? styles.fail : common.badgeWarning}>
                          {trans(item.outcome === "FAIL" ? "matching.exclusions.fail" : "matching.exclusions.review")}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Eye aria-hidden className={common.iconMuted} />
                {trans("matching.exclusions.whyTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <dl className={styles.why}>
                {(["You", "Them", "Us"] as const).map((who) => (
                  <div key={who} className={styles.whyRow}>
                    <dt>{trans(`matching.exclusions.why${who}`)}</dt>
                    <dd>{trans(`matching.exclusions.why${who}Text`)}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Archive aria-hidden className={common.iconMuted} />
                {trans("matching.exclusions.keepTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <p className={styles.body}>{trans("matching.exclusions.keepText")}</p>
              <p className={common.hint}>{trans("matching.exclusions.keepHint")}</p>
            </CardContent>
          </Card>
          <div className={styles.names}>
            <EyeOff aria-hidden className={common.iconSmall} />
            <div>
              <p className={styles.namesTitle}>{trans("matching.exclusions.namesTitle")}</p>
              <p className={styles.body}>{trans("matching.exclusions.namesText")}</p>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}

export { CampaignExclusionsPage as Component };
