import {
  AlertTriangle,
  BookOpen,
  Building2,
  ChevronRight,
  CircleCheck,
  CircleDot,
  Info,
  MailOpen,
  Quote,
  RotateCcw,
  SearchX,
  Send,
  Sparkles,
  ThumbsDown,
  XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { HIDE_REASONS, useFeedMarks, type HideReason } from "@/features/creators/feedMarks";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { api } from "@/services/apiClient";
import { creatorService } from "@/services/Creators/creatorService";
import { Platform } from "@/services/Creators/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ApplyContext, ProposalSummary } from "@/services/Proposals/types";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { BrandView, OpportunityItem } from "@/services/Recommendations/types";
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
// The page is keyed by the campaign id, so opening another campaign from here (search, a brand
// page) loads it afresh instead of showing the previous one.
export function OpportunityDetailPage() {
  const { id = "" } = useParams();
  return <OpportunityDetailView key={id} id={id} />;
}

function OpportunityDetailView({ id }: { id: string }) {
  const { navigateTo } = useAppNavigate();
  const [asking, setAsking] = useState(false);
  // My stored match for this campaign. A 404 means it isn't in my feed (reached from search, a
  // brand page or a proposal): the campaign still shows, without a match.
  const item = useApi(
    (signal) => api.get<OpportunityItem>(`/creators/me/opportunities/${id}`, { signal }),
    { immediate: true },
  );
  // A 404 here means the campaign isn't open for applications; the rest of the page still shows.
  const ctx = useApi((signal) => proposalService.applyContext(signal, id), { immediate: true });
  // The grounded "why" needs a stored score, so it is asked for only once the feed item exists.
  const explanation = useApi((signal) => recommendationService.creatorExplanation(signal, id));
  const explain = explanation.execute;
  const scored = Boolean(item.data);
  useEffect(() => {
    if (scored) void explain();
  }, [scored, explain]);
  // The brand's track record (real deals) for the About card; the card works without it.
  const brandView = useApi((signal) => recommendationService.brandView(signal, id), {
    immediate: true,
  });
  const proposals = useApi((signal) => proposalService.list(signal, "all"), { immediate: true });
  const me = useApi(creatorService.getMine, { immediate: true });
  const { marks, hide, unhide } = useFeedMarks(me.data?.id);

  const notInFeed = item.errorResponse?.status === 404;
  const closed = ctx.errorResponse?.status === 404;
  if (item.error && !notInFeed)
    return <ErrorScreen error={item.error} onRetry={() => void item.execute()} />;
  if (ctx.error && !closed)
    return <ErrorScreen error={ctx.error} onRetry={() => void ctx.execute()} />;
  if ((!item.data && !notInFeed) || (!ctx.data && !closed)) return <PageLoader />;

  const o = item.data ?? null;
  const c = ctx.data ?? null;
  // Neither my feed nor the open campaigns know it: it was closed, removed or never published.
  if (!o && !c)
    return (
      <section className={styles.root}>
        <Breadcrumb
          items={[
            { label: trans("opportunityDetail.crumb"), to: paths.dashboard.opportunities },
            { label: trans("opportunityDetail.gone.crumb") },
          ]}
        />
        <Card className={common.cardRoomy}>
          <CardContent>
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <SearchX />
                </EmptyMedia>
                <EmptyTitle>{trans("opportunityDetail.gone.title")}</EmptyTitle>
                <EmptyDescription>{trans("opportunityDetail.gone.body")}</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Link to={paths.dashboard.opportunities} className={buttonVariants()}>
                  {trans("opportunityDetail.gone.back")}
                </Link>
              </EmptyContent>
            </Empty>
          </CardContent>
        </Card>
      </section>
    );

  const title = o?.campaign.title ?? c?.title ?? "";
  const brand = c?.brand_name || o?.campaign.brand_name || "";
  const from = c?.starts_on ?? o?.campaign.starts_on ?? null;
  const to = c?.ends_on ?? o?.campaign.ends_on ?? null;
  const reciprocal = o?.scores.reciprocal ?? c?.reciprocal ?? null;
  const open = c?.open_proposal_id
    ? (proposals.data?.items.find((x) => x.id === c.open_proposal_id) ?? null)
    : null;
  // An open proposal the brand started is an invitation; one I started is my application.
  const invitation = open?.initiated_by === "BRAND" ? open : null;
  const applied = Boolean(c?.open_proposal_id) && !invitation;
  const record = brandView.data?.track_record ?? null;
  const hiddenReason = marks.hidden[id];
  const canHide = Boolean(me.data) && !c?.open_proposal_id;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.stackSmall}>
          <Breadcrumb
            items={[
              { label: trans("opportunityDetail.crumb"), to: paths.dashboard.opportunities },
              { label: title },
            ]}
          />
          <div className={styles.identity}>
            <span className={styles.avatar} aria-hidden>
              {initials(brand)}
            </span>
            <div className={common.textColumn}>
              <h1 className={styles.titleLine}>
                {title}
                <Badge
                  variant="outline"
                  className={mergeClassProp(
                    applied && common.badgeSuccess,
                    Boolean(invitation) && common.badgeDestructive,
                    closed && common.badgeWarning,
                  )}
                >
                  {trans(
                    closed
                      ? "opportunityDetail.status.closed"
                      : invitation
                        ? "opportunityDetail.status.invited"
                        : applied
                          ? "opportunityDetail.status.applied"
                          : "opportunityDetail.status.open",
                  )}
                </Badge>
              </h1>
              <p className={common.hint}>
                {[
                  brand,
                  c?.brand_city,
                  windowText(from, to),
                  record?.completed
                    ? trans(
                        record.completed === 1
                          ? "opportunityDetail.pastOne"
                          : "opportunityDetail.past",
                        { n: record.completed },
                      )
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
          </div>
        </div>
        <div className={common.rowWrap}>
          {reciprocal !== null ? <MatchBadge value={reciprocal} large /> : null}
          {canHide && !hiddenReason ? (
            <Button type="button" variant="outline" onClick={() => setAsking(true)}>
              <ThumbsDown data-icon="inline-start" />
              {trans("opportunityDetail.notForMe.button")}
            </Button>
          ) : null}
          <ApplyButton c={c} id={id} invitation={invitation} />
        </div>
      </header>

      {invitation ? (
        <Alert className={styles.invited}>
          <MailOpen />
          <AlertDescription className={styles.noteRow}>
            <span>
              {invitation.amount !== null
                ? trans("opportunityDetail.invitedNoteAmount", {
                    brand,
                    amount: formatCurrency(invitation.amount, invitation.currency),
                  })
                : trans("opportunityDetail.invitedNote", { brand })}
            </span>
            <Link to={paths.dashboard.proposalDetail(invitation.id)} className={common.link}>
              {trans("opportunityDetail.reviewInvitation")}
            </Link>
          </AlertDescription>
        </Alert>
      ) : closed ? (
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

      {hiddenReason ? (
        <Alert>
          <ThumbsDown />
          <AlertDescription className={styles.noteRow}>
            <span>
              {trans("opportunityDetail.notForMe.hiddenNote", {
                reason: trans(`opportunityDetail.notForMe.reasons.${hiddenReason}`),
              })}
            </span>
            <Button type="button" variant="outline" size="sm" onClick={() => unhide(id)}>
              <RotateCcw data-icon="inline-start" />
              {trans("opportunityDetail.notForMe.restore")}
            </Button>
          </AlertDescription>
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
              {o ? (
                <>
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
                    <Badge className={common.badgeWarning}>
                      {trans("opportunities.reviewNote")}
                    </Badge>
                  ) : null}
                </>
              ) : (
                <p className={common.mutedText}>
                  {trans("opportunityDetail.notInFeed")}{" "}
                  <Link to={`${paths.dashboard.opportunities}#left-out`} className={common.link}>
                    {trans("opportunityDetail.notInFeedLink")}
                  </Link>
                </p>
              )}
              <dl className={styles.facts}>
                {c ? (
                  <>
                    <Fact label={trans("opportunityDetail.facts.money")} value={moneyText(c)} />
                    <Fact label={trans("opportunityDetail.facts.timing")} value={timingText(c)} />
                  </>
                ) : null}
                {o ? (
                  <Fact label={trans("opportunityDetail.facts.values")} value={valuesText(o)} />
                ) : null}
                {o && typeof o.components.sc_accepted === "number" ? (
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

          <AboutCard
            id={id}
            brand={brand}
            c={c}
            record={record}
            from={from}
            to={to}
            canOpenBrand={!brandView.error}
          />

          <div className={styles.decide}>
            {canHide && !hiddenReason ? (
              <Button type="button" variant="outline" onClick={() => setAsking(true)}>
                {trans("opportunityDetail.notForMe.button")}
              </Button>
            ) : null}
            <ApplyButton c={c} id={id} invitation={invitation} wide />
          </div>
        </aside>
      </div>

      <NotForMeDialog
        open={asking}
        title={title}
        onClose={() => setAsking(false)}
        onConfirm={(reason) => {
          hide(id, reason);
          setAsking(false);
          toast.success(trans("opportunityDetail.notForMe.done"));
          navigateTo(paths.dashboard.opportunities);
        }}
      />
    </section>
  );
}

// "Not for me": pick a reason, and the campaign leaves my feed (it can be put back).
function NotForMeDialog({
  open,
  title,
  onClose,
  onConfirm,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  onConfirm: (reason: HideReason) => void;
}) {
  const [reason, setReason] = useState<HideReason>("pay");
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{trans("opportunityDetail.notForMe.title")}</DialogTitle>
          <DialogDescription>
            {trans("opportunityDetail.notForMe.body", { title })}
          </DialogDescription>
        </DialogHeader>
        <RadioGroup
          value={reason}
          onValueChange={(value) => setReason(value as HideReason)}
          aria-label={trans("opportunityDetail.notForMe.title")}
        >
          {HIDE_REASONS.map((r) => (
            <label key={r} className={styles.reason}>
              <RadioGroupItem value={r} />
              {trans(`opportunityDetail.notForMe.reasons.${r}`)}
            </label>
          ))}
        </RadioGroup>
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={onClose}>
            {trans("opportunityDetail.notForMe.cancel")}
          </Button>
          <Button type="button" onClick={() => onConfirm(reason)}>
            {trans("opportunityDetail.notForMe.confirm")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// About the brand: how it has actually paid, rated and replied on BrandBridge, where it is
// based, then the way to its documents (B15) and its page (B16).
function AboutCard({
  id,
  brand,
  c,
  record,
  from,
  to,
  canOpenBrand,
}: {
  id: string;
  brand: string;
  c: ApplyContext | null;
  record: BrandView["track_record"] | null;
  from: string | null;
  to: string | null;
  canOpenBrand: boolean;
}) {
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <Building2 className={common.iconMuted} aria-hidden />
          {trans("opportunityDetail.aboutTitle", { brand })}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        <dl className={styles.facts}>
          {record ? (
            <>
              <Fact
                label={trans("opportunityDetail.about.paysIn")}
                value={
                  record.pays_within_days !== null
                    ? trans("opportunityDetail.about.paysInValue", {
                        days: Math.round(record.pays_within_days),
                        n: record.paid,
                      })
                    : trans("opportunityDetail.about.unknown")
                }
              />
              <Fact
                label={trans("opportunityDetail.about.rating")}
                value={
                  record.rating !== null
                    ? trans("opportunityDetail.about.ratingValue", { rating: record.rating })
                    : trans("opportunityDetail.about.unknown")
                }
              />
              <Fact
                label={trans("opportunityDetail.about.replies")}
                value={
                  record.reply_hours !== null
                    ? trans("opportunityDetail.about.repliesValue", {
                        hours: Math.round(record.reply_hours),
                      })
                    : trans("opportunityDetail.about.unknown")
                }
              />
            </>
          ) : null}
          {c?.brand_city ? (
            <Fact label={trans("opportunityDetail.about.basedIn")} value={c.brand_city} />
          ) : null}
          {c?.brand_industry ? (
            <Fact label={trans("opportunityDetail.about.industry")} value={c.brand_industry} />
          ) : null}
          {from || to ? (
            <Fact label={trans("opportunityDetail.about.window")} value={windowText(from, to)} />
          ) : null}
        </dl>
        {record ? <p className={common.hint}>{trans("opportunityDetail.about.note")}</p> : null}
        {canOpenBrand ? (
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
        ) : null}
      </CardContent>
    </Card>
  );
}

// Apply (to C01); "View application" once my proposal is open; "Review invitation" when the
// brand's offer is the open proposal; nothing when the campaign is closed.
function ApplyButton({
  c,
  id,
  invitation,
  wide,
}: {
  c: ApplyContext | null;
  id: string;
  invitation: ProposalSummary | null;
  wide?: boolean;
}) {
  if (!c) return null;
  const className = mergeClassProp(buttonVariants(), wide && common.grow);
  return c.open_proposal_id ? (
    <Link to={paths.dashboard.proposalDetail(c.open_proposal_id)} className={className}>
      {trans(
        invitation ? "opportunityDetail.reviewInvitation" : "opportunityDetail.viewApplication",
      )}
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
