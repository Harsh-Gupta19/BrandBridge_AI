import {
  AlertTriangle,
  BookOpen,
  Building2,
  ChevronRight,
  CircleCheck,
  CircleDot,
  Info,
  Quote,
  Send,
  Sparkles,
  XCircle,
} from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { api } from "@/services/apiClient";
import { Platform } from "@/services/Creators/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ApplyContext } from "@/services/Proposals/types";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { OpportunityItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { DualScore, MatchBadge } from "../campaigns/discovery/DualScore";
import { initials, percent } from "../campaigns/discovery/format";
import { deliverableLabel } from "../proposals/deliverables";
import styles from "./OpportunityDetailPage.module.scss";

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

function windowText(from: string | null, to: string | null) {
  return from || to ? `${shortDate(from)}–${shortDate(to)}` : "";
}

function platformOf(value: string | null): Platform | null {
  return value && (Object.values(Platform) as string[]).includes(value)
    ? (value as Platform)
    : null;
}

// B12 · One campaign as the creator sees it, to decide whether to apply: the brief word for
// word, the ask priced at my own card against their cap, the rules I'd agree to, why it suits
// me from both sides, and anything worth weighing (dates, slots, exclusivity, floor).
export function OpportunityDetailPage() {
  const { id = "" } = useParams();
  const item = useApi(
    (signal) => api.get<OpportunityItem>(`/creators/me/opportunities/${id}`, { signal }),
    { immediate: true },
  );
  // A 404 here means the campaign isn't open for applications; the rest of the page still shows.
  const ctx = useApi((signal) => proposalService.applyContext(signal, id), { immediate: true });
  const explanation = useApi((signal) => recommendationService.creatorExplanation(signal, id), {
    immediate: true,
  });

  if (item.error) return <ErrorScreen error={item.error} onRetry={() => void item.execute()} />;
  const closed = ctx.errorResponse?.status === 404;
  if (ctx.error && !closed)
    return <ErrorScreen error={ctx.error} onRetry={() => void ctx.execute()} />;
  if (!item.data || (!ctx.data && !closed)) return <PageLoader />;

  const o = item.data;
  const c = ctx.data ?? null;
  const brand = c?.brand_name || o.campaign.brand_name;
  const from = c?.starts_on ?? o.campaign.starts_on;
  const to = c?.ends_on ?? o.campaign.ends_on;
  const applied = Boolean(c?.open_proposal_id);

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.stackSmall}>
          <Breadcrumb
            items={[
              { label: trans("opportunityDetail.crumb"), to: paths.dashboard.opportunities },
              { label: o.campaign.title },
            ]}
          />
          <div className={styles.identity}>
            <span className={styles.avatar} aria-hidden>
              {initials(brand)}
            </span>
            <div className={common.textColumn}>
              <h1 className={styles.titleLine}>
                {o.campaign.title}
                <Badge
                  variant="outline"
                  className={mergeClassProp(
                    applied && common.badgeSuccess,
                    closed && common.badgeWarning,
                  )}
                >
                  {trans(
                    closed
                      ? "opportunityDetail.status.closed"
                      : applied
                        ? "opportunityDetail.status.applied"
                        : "opportunityDetail.status.open",
                  )}
                </Badge>
              </h1>
              <p className={common.hint}>
                {[brand, c?.brand_city, windowText(from, to)].filter(Boolean).join(" · ")}
              </p>
            </div>
          </div>
        </div>
        <div className={common.rowWrap}>
          <MatchBadge value={o.scores.reciprocal} large />
          <ApplyButton c={c} id={id} />
        </div>
      </header>

      {closed ? (
        <Alert>
          <Info />
          <AlertDescription>{trans("opportunityDetail.closedNote")}</AlertDescription>
        </Alert>
      ) : applied ? (
        <Alert>
          <CircleCheck />
          <AlertDescription>{trans("opportunityDetail.appliedNote", { brand })}</AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.columns}>
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Quote className={common.iconMuted} aria-hidden />
                {trans("opportunityDetail.briefTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {c?.brief ? (
                <blockquote className={styles.brief}>{c.brief}</blockquote>
              ) : (
                <p className={common.hint}>{trans("opportunityDetail.briefEmpty", { brand })}</p>
              )}
              <p className={common.hint}>{trans("opportunityDetail.briefNote", { brand })}</p>
            </CardContent>
          </Card>

          {c ? <AskCard c={c} /> : null}
          {c ? <RulesCard c={c} /> : null}
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Sparkles className={common.iconMuted} aria-hidden />
                {trans("opportunityDetail.whyTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <div className={styles.scoreRow}>
                <span className={styles.bigMatch}>{percent(o.scores.reciprocal)}</span>
                <DualScore
                  brand={o.scores.creator_side}
                  creator={o.scores.brand_side}
                  brandLabel={trans("opportunityDetail.forYou")}
                  creatorLabel={trans("opportunityDetail.forThem")}
                />
              </div>
              <p className={common.hint}>
                {explanation.data?.text ??
                  trans("opportunityDetail.bothSides", {
                    match: percent(o.scores.reciprocal),
                    you: percent(o.scores.creator_side),
                    them: percent(o.scores.brand_side),
                    brand,
                  })}
              </p>
              {o.eligibility_status !== "PASS" ? (
                <Badge className={common.badgeWarning}>{trans("opportunities.reviewNote")}</Badge>
              ) : null}
              <dl className={styles.facts}>
                {c ? (
                  <>
                    <Fact label={trans("opportunityDetail.facts.money")} value={moneyText(c)} />
                    <Fact label={trans("opportunityDetail.facts.timing")} value={timingText(c)} />
                  </>
                ) : null}
                <Fact label={trans("opportunityDetail.facts.values")} value={valuesText(o)} />
                {typeof o.components.sc_accepted === "number" ? (
                  <Fact
                    label={trans("opportunityDetail.facts.topic")}
                    value={trans(
                      o.components.sc_accepted >= 1
                        ? "opportunityDetail.topic.yes"
                        : "opportunityDetail.topic.no",
                    )}
                  />
                ) : null}
              </dl>
            </CardContent>
          </Card>

          {c ? <WeighCard c={c} /> : null}

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Building2 className={common.iconMuted} aria-hidden />
                {trans("opportunityDetail.aboutTitle", { brand })}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <dl className={styles.facts}>
                {c?.brand_industry ? (
                  <Fact
                    label={trans("opportunityDetail.about.industry")}
                    value={c.brand_industry}
                  />
                ) : null}
                {c?.brand_city ? (
                  <Fact label={trans("opportunityDetail.about.basedIn")} value={c.brand_city} />
                ) : null}
                {from || to ? (
                  <Fact
                    label={trans("opportunityDetail.about.window")}
                    value={windowText(from, to)}
                  />
                ) : null}
              </dl>
              <div className={styles.brandLinks}>
                <Link
                  to={paths.dashboard.opportunityKnowledge(id)}
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  <BookOpen data-icon="inline-start" />
                  {trans("opportunityDetail.askRules")}
                </Link>
                <Link
                  to={paths.dashboard.brandView(id)}
                  className={buttonVariants({ variant: "ghost", size: "sm" })}
                >
                  {trans("opportunityDetail.brandPage")}
                  <ChevronRight data-icon="inline-end" />
                </Link>
              </div>
            </CardContent>
          </Card>

          <ApplyButton c={c} id={id} wide />
        </aside>
      </div>
    </section>
  );
}

// Apply (to C01), or "View application" once a proposal is open; nothing when closed.
function ApplyButton({ c, id, wide }: { c: ApplyContext | null; id: string; wide?: boolean }) {
  if (!c) return null;
  const className = mergeClassProp(buttonVariants(), wide && common.fullWidth);
  return c.open_proposal_id ? (
    <Link to={paths.dashboard.proposalDetail(c.open_proposal_id)} className={className}>
      {trans("opportunityDetail.viewApplication")}
    </Link>
  ) : (
    <Link to={paths.dashboard.opportunityApply(id)} className={className}>
      <Send data-icon="inline-start" />
      {trans("opportunityDetail.apply")}
    </Link>
  );
}

// The brief's deliverables priced at my card, the card total against their cap.
function AskCard({ c }: { c: ApplyContext }) {
  const total = c.card_total;
  const note =
    total === null
      ? trans("opportunityDetail.capUnknown")
      : c.cap === null
        ? trans("opportunityDetail.capNone")
        : total === c.cap
          ? trans("opportunityDetail.capAt")
          : total < c.cap
            ? trans("opportunityDetail.capUnder", { gap: formatCurrency(c.cap - total) })
            : trans("opportunityDetail.capOver", { gap: formatCurrency(total - c.cap) });
  const fits = total !== null && c.cap !== null && total <= c.cap;
  const over = total !== null && c.cap !== null && total > c.cap;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>{trans("opportunityDetail.askTitle")}</CardTitle>
        <CardDescription>{trans("opportunityDetail.askBody")}</CardDescription>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        {c.lines.length ? (
          <div className={styles.table} role="table">
            <div className={mergeClassProp(styles.line, styles.lineHead)} role="row">
              <span role="columnheader">{trans("opportunityDetail.columns.deliverable")}</span>
              <span role="columnheader" className={styles.center}>
                {trans("opportunityDetail.columns.qty")}
              </span>
              <span role="columnheader" className={styles.right}>
                {trans("opportunityDetail.columns.rate")}
              </span>
              <span role="columnheader" className={styles.right}>
                {trans("opportunityDetail.columns.total")}
              </span>
            </div>
            {c.lines.map((l, i) => {
              const platform = platformOf(l.platform);
              return (
                <div key={`${l.content_type}-${i}`} className={styles.line} role="row">
                  <span role="cell" className={common.row}>
                    {platform ? <PlatformIcon platform={platform} /> : null}
                    {deliverableLabel(l.content_type)}
                  </span>
                  <span role="cell" className={mergeClassProp(styles.center, common.numeric)}>
                    {l.quantity}
                  </span>
                  <span role="cell" className={mergeClassProp(styles.right, common.numeric)}>
                    {l.unit_rate !== null ? (
                      formatCurrency(l.unit_rate)
                    ) : (
                      <span className={common.hint}>{trans("opportunityDetail.notOnCard")}</span>
                    )}
                  </span>
                  <span role="cell" className={mergeClassProp(styles.right, common.numeric)}>
                    {l.unit_rate !== null ? formatCurrency(l.unit_rate * l.quantity) : "—"}
                  </span>
                </div>
              );
            })}
            <div className={mergeClassProp(styles.sumLine, styles.sumLineStrong)} role="row">
              <span role="cell">{trans("opportunityDetail.cardTotal")}</span>
              <span role="cell" className={common.numeric}>
                {total !== null ? formatCurrency(total) : "—"}
              </span>
            </div>
            <div className={mergeClassProp(styles.sumLine, styles.sumLineMuted)} role="row">
              <span role="cell">{trans("opportunityDetail.cap")}</span>
              <span role="cell" className={common.numeric}>
                {c.cap !== null ? formatCurrency(c.cap) : trans("opportunityDetail.capNotStated")}
              </span>
            </div>
          </div>
        ) : (
          <p className={common.hint}>{trans("opportunityDetail.askEmpty")}</p>
        )}
        <p
          className={mergeClassProp(
            styles.capNote,
            fits && styles.capNoteFits,
            over && styles.capNoteOver,
          )}
        >
          {over ? (
            <AlertTriangle className={common.iconSmall} aria-hidden />
          ) : fits ? (
            <CircleCheck className={common.iconSmall} aria-hidden />
          ) : (
            <Info className={common.iconSmall} aria-hidden />
          )}
          {note}
        </p>
      </CardContent>
    </Card>
  );
}

// The brief's mandatory rules and its exclusivity: the clauses an agreement would carry.
function RulesCard({ c }: { c: ApplyContext }) {
  const rules = [...c.constraints];
  if (c.exclusivity_days)
    rules.push(
      trans("opportunityDetail.exclusivityRule", {
        days: c.exclusivity_days,
        scope: c.exclusivity_scope || trans("proposals.detail.competitors"),
      }),
    );
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>{trans("opportunityDetail.rulesTitle")}</CardTitle>
        <CardDescription>{trans("opportunityDetail.rulesBody")}</CardDescription>
      </CardHeader>
      <CardContent>
        {rules.length ? (
          <ul className={styles.rules}>
            {rules.map((rule) => (
              <li key={rule} className={styles.rule}>
                <CircleDot
                  className={mergeClassProp(common.iconSmall, styles.ruleIcon)}
                  aria-hidden
                />
                <span className={common.grow}>{rule}</span>
                <Badge variant="secondary">{trans("opportunityDetail.fromBrief")}</Badge>
              </li>
            ))}
          </ul>
        ) : (
          <p className={common.hint}>{trans("opportunityDetail.rulesEmpty")}</p>
        )}
      </CardContent>
    </Card>
  );
}

// The apply checks that need a second look (a clash, no slots, exclusivity, under my floor).
function WeighCard({ c }: { c: ApplyContext }) {
  const flagged = c.checks.filter((check) => check.status === "WARN" || check.status === "BLOCK");
  if (!flagged.length) return null;
  const values = {
    floor: c.floor !== null ? formatCurrency(c.floor) : "",
    asking: c.card_total !== null ? formatCurrency(c.card_total) : "",
    brand: c.brand_name,
    from: shortDate(c.starts_on),
    to: shortDate(c.ends_on),
    used: c.slots_used,
    total: c.slots_total ?? 0,
    days: c.exclusivity_days ?? 0,
    scope: c.exclusivity_scope || trans("proposals.detail.competitors"),
  };
  return (
    <div className={styles.weigh} role="note">
      <p className={styles.weighTitle}>
        <AlertTriangle className={common.iconSmall} aria-hidden />
        {trans("opportunityDetail.weighTitle")}
      </p>
      {flagged.map((check) => (
        <div key={check.key} className={styles.weighItem}>
          {check.status === "BLOCK" ? (
            <XCircle className={mergeClassProp(common.iconSmall, styles.blockIcon)} aria-hidden />
          ) : null}
          <strong>
            {trans(`apply.checks.${check.key}.${check.status}.title` as never, values)}
          </strong>
          <span>{trans(`apply.checks.${check.key}.${check.status}.body` as never, values)}</span>
        </div>
      ))}
    </div>
  );
}

function moneyText(c: ApplyContext) {
  if (c.card_total === null) return trans("opportunityDetail.money.unknown");
  if (c.cap === null) return trans("opportunityDetail.money.none");
  return trans(
    c.card_total <= c.cap ? "opportunityDetail.money.full" : "opportunityDetail.money.below",
  );
}

function timingText(c: ApplyContext) {
  const status = c.checks.find((check) => check.key === "dates")?.status;
  const key = status === "OK" || status === "WARN" ? status : "UNKNOWN";
  return trans(`opportunityDetail.timing.${key}`, {
    from: shortDate(c.starts_on),
    to: shortDate(c.ends_on),
  });
}

function valuesText(o: OpportunityItem) {
  const v = o.components.sc_values;
  if (typeof v !== "number") return trans("opportunityDetail.values.unknown");
  return trans(
    v >= 1
      ? "opportunityDetail.values.fit"
      : v <= 0
        ? "opportunityDetail.values.conflict"
        : "opportunityDetail.values.unknown",
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className={styles.fact}>
      <dt className={styles.factLabel}>{label}</dt>
      <dd className={styles.factValue}>{value}</dd>
    </div>
  );
}

export { OpportunityDetailPage as Component };
