import {
  ArrowDownLeft,
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  CalendarClock,
  Check,
  CircleHelp,
  ExternalLink,
  Handshake,
  History,
  Lightbulb,
  Lock,
  Pencil,
  Repeat,
  Sparkles,
  Undo2,
  User,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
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
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ProposalDetail, ProposalVersion, Side } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { DualScore, MatchBadge } from "../campaigns/discovery/DualScore";
import { initials, percent } from "../campaigns/discovery/format";
import { deliverableLabel, describeDeliverables } from "./deliverables";
import { proposalState, stateBadgeClass } from "./proposalState";
import styles from "./ProposalDetailPage.module.scss";
import { ThreadCard } from "./ThreadCard";

type Action = "accept" | "reject" | "withdraw" | "counter" | "message";
type Confirm = "accept" | "reject" | "withdraw" | null;

const MESSAGE_INPUT = "proposal-reply";

function stamp(iso: string | null) {
  return iso
    ? new Date(iso).toLocaleString(undefined, {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
}

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

function money(value: number | null, currency = "INR") {
  return value === null ? "—" : formatCurrency(value, currency);
}

// Average hours between the other side's version and my next one (C04 "Your reply").
function replyHours(versions: ProposalVersion[], mySide: Side): number | null {
  const gaps: number[] = [];
  for (let i = 1; i < versions.length; i += 1) {
    const prev = versions[i - 1];
    const cur = versions[i];
    if (cur.created_by_role === mySide && prev.created_by_role !== mySide) {
      if (prev.created_at && cur.created_at)
        gaps.push((Date.parse(cur.created_at) - Date.parse(prev.created_at)) / 3_600_000);
    }
  }
  return gaps.length ? gaps.reduce((a, b) => a + b, 0) / gaps.length : null;
}

// C02 · An invitation (or application) arrives, and C04 · the negotiation thread, with the
// C05 accept dialog. The first offer, still waiting on me, reads as an invitation: the offer
// next to the creator's own card, the message, the brief and why they were picked. After the
// first counter it reads as a thread: every version kept, the messages, the current terms and
// only the moves open to me.
export function ProposalDetailPage() {
  const { id = "" } = useParams();
  const [composer, setComposer] = useState(false);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [data, setData] = useState<ProposalDetail>();
  const load = useApi((signal) => proposalService.get(signal, id), {
    immediate: true,
    onSuccess: setData,
  });
  const act = useApi(
    (signal, action: Action, body?: string) => {
      if (action === "counter")
        return proposalService.counter(signal, id, {
          amount: amount ? Number(amount) : null,
          message: note || null,
        });
      if (action === "message") return proposalService.message(signal, id, body ?? "");
      return proposalService[action](signal, id);
    },
    {
      onSuccess: (next) => {
        setData(next);
        setComposer(false);
        setConfirm(null);
        setAmount("");
        setNote("");
      },
    },
  );

  if (load.error) return <ErrorScreen error={load.error} onRetry={() => void load.execute()} />;
  if (!data) return <PageLoader />;
  const p = data;
  const ctx = p.context;
  const perms = p.permissions;
  const isBrand = p.my_side === "BRAND";
  const other = isBrand ? p.creator.name : p.brand.name;
  const open = perms.can_counter;
  const state = proposalState(p);
  const invitation = open && p.versions.length <= 1 && p.waiting_on === "ME";
  const latest = p.versions[p.versions.length - 1];
  const first = p.versions[0];
  const card = ctx.card_total;

  const openCounter = (prefill: number | null) => {
    setAmount(prefill !== null ? String(prefill) : "");
    setComposer(true);
  };

  const title = invitation
    ? trans(`proposals.detail.arrived.${p.initiated_by}.${p.my_side}` as never, { name: other })
    : `${other} · ${p.campaign.title}`;
  const subtitle = invitation
    ? [p.campaign.title, trans("proposals.detail.sentAt", { when: stamp(p.created_at) })]
    : [
        trans(`proposals.detail.kind.${p.initiated_by}`),
        trans("proposals.detail.versions", { n: p.versions.length }),
        trans("proposals.detail.updated", { when: timeAgo(p.updated_at) }),
      ];

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("proposals.title"), to: paths.dashboard.proposals },
              {
                label: invitation
                  ? trans(`proposals.detail.crumb.${p.initiated_by}`)
                  : p.campaign.title,
              },
            ]}
          />
          <h1 className={styles.titleLine}>
            {title}
            <Badge
              variant={stateBadgeClass(state) ? undefined : "outline"}
              className={stateBadgeClass(state)}
            >
              {p.box === "incoming" ? (
                <ArrowDownLeft data-icon="inline-start" />
              ) : (
                <ArrowUpRight data-icon="inline-start" />
              )}
              {trans(`proposals.state.${state}`)}
            </Badge>
          </h1>
          <p className={common.pageDescription}>{subtitle.join(" · ")}</p>
        </div>
        <Link
          to={
            isBrand
              ? paths.dashboard.campaignDetail(p.campaign.id)
              : paths.dashboard.opportunityDetail(p.campaign.id)
          }
          className={buttonVariants({ variant: "outline" })}
        >
          <ExternalLink data-icon="inline-start" />
          {trans("proposals.detail.openCampaign")}
        </Link>
      </header>

      <div className={styles.columns}>
        <div className={common.stack}>
          {invitation ? (
            <>
              <OfferCard p={p} other={other} />
              {p.message ? (
                <Card className={common.cardRoomy}>
                  <CardHeader>
                    <CardTitle className={common.cardTitle}>
                      {trans("proposals.detail.theirMessage")}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className={styles.messageBlock}>
                    <span className={styles.avatar} aria-hidden>
                      {initials(other)}
                    </span>
                    <div className={common.stackSmall}>
                      <span className={common.row}>
                        <strong>{isBrand ? other : ctx.brand_contact || other}</strong>
                        <span className={common.hint}>
                          {isBrand ? "" : `${other} · `}
                          {stamp(p.created_at)}
                        </span>
                      </span>
                      <blockquote className={styles.messageQuote}>{p.message}</blockquote>
                      {p.ai_assisted ? (
                        <span className={common.row}>
                          <Badge variant="secondary">
                            <Sparkles data-icon="inline-start" />
                            {trans("proposals.detail.aiDraft")}
                          </Badge>
                          <span className={common.hint}>
                            {trans("proposals.detail.aiDisclosed", { name: other })}
                          </span>
                        </span>
                      ) : null}
                    </div>
                  </CardContent>
                </Card>
              ) : null}
              <BriefCard p={p} />
              <div className={styles.actionBar}>
                {perms.can_reject ? (
                  <Button type="button" variant="ghost" onClick={() => setConfirm("reject")}>
                    <X data-icon="inline-start" />
                    {trans("proposals.detail.decline")}
                  </Button>
                ) : (
                  <span />
                )}
                <div className={common.rowWrap}>
                  {perms.can_accept ? (
                    <Button type="button" variant="outline" onClick={() => setConfirm("accept")}>
                      {trans("proposals.detail.acceptAmount", {
                        amount: money(p.amount, p.currency),
                      })}
                    </Button>
                  ) : null}
                  <Button
                    type="button"
                    onClick={() =>
                      openCounter(
                        !isBrand && card !== null && (p.amount === null || card > p.amount)
                          ? card
                          : p.amount,
                      )
                    }
                  >
                    <Repeat data-icon="inline-start" />
                    {!isBrand && card !== null && (p.amount === null || card > p.amount)
                      ? trans("proposals.detail.counterAt", { amount: money(card, p.currency) })
                      : trans("proposals.detail.counter")}
                  </Button>
                </div>
              </div>
            </>
          ) : (
            <>
              <Card className={common.cardRoomy}>
                <CardHeader>
                  <CardTitle className={common.cardTitleWithIcon}>
                    <History className={common.iconMuted} aria-hidden />
                    {trans("proposals.detail.history")}
                  </CardTitle>
                  <CardDescription>
                    {trans("proposals.detail.historyCount", {
                      n: p.versions.length,
                      rounds: Math.max(0, p.versions.length - 1),
                    })}
                  </CardDescription>
                </CardHeader>
                <CardContent className={common.stackSmall}>
                  <ol className={styles.versions}>
                    {p.versions.map((v, i) => (
                      <VersionCard
                        key={v.version_no}
                        v={v}
                        prev={i > 0 ? p.versions[i - 1] : null}
                        latest={v === latest}
                        mine={v.created_by_role === p.my_side}
                        name={v.created_by_role === "BRAND" ? p.brand.name : p.creator.name}
                      />
                    ))}
                  </ol>
                  <p className={mergeClassProp(common.hint, common.row)}>
                    <History className={common.iconSmall} aria-hidden />
                    {trans("proposals.detail.kept")}
                  </p>
                </CardContent>
              </Card>
              <ThreadCard
                messages={p.messages}
                mySide={p.my_side}
                otherName={other}
                sending={act.isLoading}
                onSend={(body) => act.execute("message", body)}
                inputId={MESSAGE_INPUT}
              />
            </>
          )}

          {composer ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("proposals.detail.counterTitle")}
                </CardTitle>
                <CardDescription>{trans("proposals.detail.counterBody")}</CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  className={styles.counterForm}
                  onSubmit={(event) => {
                    event.preventDefault();
                    void act.execute("counter");
                  }}
                >
                  <label className={styles.field}>
                    <span className={common.eyebrow}>
                      {trans("proposals.detail.counterAmount")}
                    </span>
                    <Input
                      type="number"
                      min={0}
                      step={100}
                      value={amount}
                      onChange={(event) => setAmount(event.target.value)}
                      placeholder={p.amount !== null ? String(p.amount) : "0"}
                    />
                  </label>
                  <label className={styles.field}>
                    <span className={common.eyebrow}>
                      {trans("proposals.detail.counterMessage")}
                    </span>
                    <Textarea
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      maxLength={2000}
                      rows={3}
                      placeholder={trans("proposals.detail.counterPlaceholder")}
                    />
                  </label>
                  <div className={common.rowWrap}>
                    <Button type="submit" disabled={act.isLoading || (!amount && !note)}>
                      {act.isLoading ? <Spinner data-icon="inline-start" /> : null}
                      {trans("proposals.detail.sendCounter")}
                    </Button>
                    <Button type="button" variant="ghost" onClick={() => setComposer(false)}>
                      {trans("proposals.detail.cancel")}
                    </Button>
                  </div>
                </form>
              </CardContent>
            </Card>
          ) : null}
          {act.error ? (
            <Alert variant="destructive">
              <AlertDescription>{act.error.message}</AlertDescription>
            </Alert>
          ) : null}
        </div>

        <aside className={common.stack}>
          {invitation ? (
            <>
              <PartyCard p={p} other={other} />
              <WhyCard p={p} other={other} />
              {perms.can_reject ? (
                <Card className={common.cardCompact}>
                  <CardContent className={styles.note}>
                    <CircleHelp className={common.iconMuted} aria-hidden />
                    <span className={common.stackSmall}>
                      <strong>{trans("proposals.detail.cheapTitle")}</strong>
                      <span className={common.hint}>
                        {trans("proposals.detail.cheapBody", { name: other })}
                      </span>
                    </span>
                  </CardContent>
                </Card>
              ) : null}
            </>
          ) : (
            <>
              <Card className={common.cardRoomy}>
                <CardHeader>
                  <CardTitle className={common.cardTitle}>
                    {trans("proposals.detail.terms")}
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <dl className={styles.facts}>
                    <Fact
                      label={trans("proposals.detail.amount")}
                      value={`${money(p.amount, p.currency)} · ${p.collaboration_model.toLowerCase()}`}
                    />
                    <Fact
                      label={trans("proposals.detail.deliverables")}
                      value={describeDeliverables(p.deliverables) || "—"}
                    />
                    {ctx.starts_on || ctx.ends_on ? (
                      <Fact
                        label={trans("proposals.detail.window")}
                        value={`${shortDate(ctx.starts_on)} – ${shortDate(ctx.ends_on)}`}
                      />
                    ) : null}
                    {ctx.exclusivity_days ? (
                      <Fact
                        label={trans("proposals.detail.exclusivity")}
                        value={trans("proposals.detail.exclusivityValue", {
                          days: ctx.exclusivity_days,
                          scope: ctx.exclusivity_scope || trans("proposals.detail.competitors"),
                        })}
                      />
                    ) : null}
                    <Fact
                      label={trans("proposals.detail.version")}
                      value={
                        latest
                          ? latest.created_by_role === p.my_side
                            ? trans(
                                open
                                  ? "proposals.detail.versionMineWaiting"
                                  : "proposals.detail.versionMine",
                                { n: latest.version_no, name: other },
                              )
                            : trans("proposals.detail.versionTheirs", {
                                n: latest.version_no,
                                name: other,
                              })
                          : "—"
                      }
                    />
                  </dl>
                </CardContent>
              </Card>

              <Card className={common.cardRoomy}>
                <CardHeader>
                  <CardTitle className={common.cardTitle}>
                    {open
                      ? trans("proposals.detail.whatYouCanDo")
                      : trans("proposals.detail.closedTitle")}
                  </CardTitle>
                </CardHeader>
                <CardContent className={styles.moves}>
                  {open ? (
                    <>
                      {perms.can_accept ? (
                        <Button type="button" onClick={() => setConfirm("accept")}>
                          <Check data-icon="inline-start" />
                          {trans("proposals.detail.acceptAmount", {
                            amount: money(p.amount, p.currency),
                          })}
                        </Button>
                      ) : null}
                      <Button type="button" variant="outline" onClick={() => openCounter(p.amount)}>
                        <Pencil data-icon="inline-start" />
                        {perms.can_accept
                          ? trans("proposals.detail.counter")
                          : trans("proposals.detail.revise")}
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => document.getElementById(MESSAGE_INPUT)?.focus()}
                      >
                        <CircleHelp data-icon="inline-start" />
                        {trans("proposals.detail.ask")}
                      </Button>
                      {perms.can_withdraw ? (
                        <Button
                          type="button"
                          variant="ghost"
                          className={styles.dangerAction}
                          onClick={() => setConfirm("withdraw")}
                        >
                          <Undo2 data-icon="inline-start" />
                          {trans("proposals.detail.withdrawMine")}
                        </Button>
                      ) : null}
                      {perms.can_reject ? (
                        <Button
                          type="button"
                          variant="ghost"
                          className={styles.dangerAction}
                          onClick={() => setConfirm("reject")}
                        >
                          <X data-icon="inline-start" />
                          {trans("proposals.detail.decline")}
                        </Button>
                      ) : null}
                      {!perms.can_accept ? (
                        <p className={mergeClassProp(common.hint, styles.lockNote)}>
                          <Lock className={common.iconSmall} aria-hidden />
                          {trans("proposals.detail.cannotAcceptOwn", { name: other })}
                        </p>
                      ) : null}
                    </>
                  ) : (
                    <>
                      <p className={common.hint}>{trans("proposals.detail.closed")}</p>
                      {p.collaboration_id ? (
                        <Link
                          to={paths.dashboard.collaborationDetail(p.collaboration_id)}
                          className={buttonVariants()}
                        >
                          <Handshake data-icon="inline-start" />
                          {trans("proposals.detail.openCollaboration")}
                        </Link>
                      ) : null}
                    </>
                  )}
                </CardContent>
              </Card>

              <Card className={common.cardCompact}>
                <CardContent className={styles.stats}>
                  <Stat
                    label={trans("proposals.detail.openingGap")}
                    value={
                      first?.amount != null && card
                        ? `${Math.round(((first.amount - card) / card) * 100)}%`
                        : "—"
                    }
                  />
                  <Stat
                    label={trans("proposals.detail.rounds")}
                    value={String(Math.max(0, p.versions.length - 1))}
                  />
                  <Stat
                    label={trans("proposals.detail.yourReply")}
                    value={(() => {
                      const h = replyHours(p.versions, p.my_side);
                      if (h === null) return "—";
                      return trans("proposals.detail.hoursMinutes", {
                        h: Math.floor(h),
                        m: Math.round((h % 1) * 60),
                      });
                    })()}
                  />
                </CardContent>
              </Card>
            </>
          )}
        </aside>
      </div>

      <AlertDialog open={confirm !== null} onOpenChange={(value) => !value && setConfirm(null)}>
        <AlertDialogContent className={styles.dialog}>
          {confirm === "accept" ? (
            <AcceptBody p={p} other={other} />
          ) : (
            <AlertDialogHeader>
              <AlertDialogTitle>
                {confirm === "withdraw"
                  ? trans("proposals.detail.withdrawTitle")
                  : trans("proposals.detail.declineTitle", { name: other })}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {confirm === "withdraw"
                  ? trans("proposals.detail.withdrawBody", { name: other })
                  : trans("proposals.detail.declineBody", { name: other })}
              </AlertDialogDescription>
            </AlertDialogHeader>
          )}
          {act.error ? (
            <Alert variant="destructive">
              <AlertDescription>{act.error.message}</AlertDescription>
            </Alert>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>{trans("proposals.detail.back")}</AlertDialogCancel>
            <Button
              type="button"
              variant={confirm === "accept" ? "default" : "destructive"}
              disabled={act.isLoading}
              onClick={() => confirm && void act.execute(confirm)}
            >
              {act.isLoading ? <Spinner data-icon="inline-start" /> : null}
              {confirm === "accept"
                ? trans("proposals.detail.acceptConfirm")
                : confirm === "withdraw"
                  ? trans("proposals.detail.withdraw")
                  : trans("proposals.detail.decline")}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

// "Their offer": each deliverable at the creator's own card, then offer vs card.
function OfferCard({ p, other }: { p: ProposalDetail; other: string }) {
  const ctx = p.context;
  const isBrand = p.my_side === "BRAND";
  const gap = p.amount !== null && ctx.card_total ? p.amount - ctx.card_total : null;
  const roomUnderCap =
    !isBrand &&
    ctx.cap !== null &&
    ctx.card_total !== null &&
    p.amount !== null &&
    p.amount < ctx.card_total &&
    ctx.card_total <= ctx.cap;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>
          {trans(isBrand ? "proposals.detail.offerTitleBrand" : "proposals.detail.offerTitle")}
        </CardTitle>
        <CardDescription>
          {[
            describeDeliverables(p.deliverables),
            p.campaign.title,
            ctx.starts_on || ctx.ends_on
              ? trans("proposals.detail.shootWindow", {
                  from: shortDate(ctx.starts_on),
                  to: shortDate(ctx.ends_on),
                })
              : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </CardDescription>
      </CardHeader>
      <CardContent className={common.stack}>
        <div className={styles.lines} role="table">
          <div className={mergeClassProp(styles.line, styles.lineHead)} role="row">
            <span role="columnheader">{trans("proposals.detail.deliverable")}</span>
            <span role="columnheader">{trans("proposals.detail.qty")}</span>
            <span role="columnheader" className={styles.right}>
              {trans(isBrand ? "proposals.detail.theirCard" : "proposals.detail.yourCard")}
            </span>
          </div>
          {ctx.card_lines.map((line, i) => (
            <div key={`${line.content_type}-${i}`} className={styles.line} role="row">
              <span role="cell">{deliverableLabel(line.content_type)}</span>
              <span role="cell" className={common.numeric}>
                {line.quantity}
              </span>
              <span role="cell" className={mergeClassProp(common.numeric, styles.right)}>
                {line.line_total !== null
                  ? formatCurrency(line.line_total)
                  : trans("proposals.detail.notOnCard")}
                {line.quantity > 1 && line.unit_rate !== null ? (
                  <span className={common.hint}>
                    {" "}
                    ({line.quantity} × {formatCurrency(line.unit_rate)})
                  </span>
                ) : null}
              </span>
            </div>
          ))}
        </div>
        <div className={styles.compare}>
          <div className={styles.compareBox}>
            <span className={common.hint}>
              {trans(
                p.last_actor === p.my_side
                  ? "proposals.detail.youOffer"
                  : "proposals.detail.theyOffer",
                { name: other },
              )}
            </span>
            <span className={styles.bigAmount}>{money(p.amount, p.currency)}</span>
            {gap !== null && gap !== 0 ? (
              <span className={common.row}>
                <Badge className={gap < 0 ? common.badgeWarning : common.badgeSuccess}>
                  {gap < 0 ? "−" : "+"}
                  {formatCurrency(Math.abs(gap))} · {gap < 0 ? "−" : "+"}
                  {Math.round((Math.abs(gap) / (ctx.card_total ?? 1)) * 100)}%
                </Badge>
                <span className={common.hint}>
                  {gap < 0
                    ? trans("proposals.detail.belowCard")
                    : trans("proposals.detail.aboveCard")}
                </span>
              </span>
            ) : null}
          </div>
          <div className={mergeClassProp(styles.compareBox, styles.compareMuted)}>
            <span className={common.hint}>
              {trans(
                isBrand ? "proposals.detail.theirCardBundle" : "proposals.detail.yourCardBundle",
              )}
            </span>
            <span className={styles.bigAmount}>{money(ctx.card_total, p.currency)}</span>
            {ctx.cap !== null ? (
              <span className={common.hint}>
                {trans(isBrand ? "proposals.detail.yourCap" : "proposals.detail.theirCap", {
                  amount: formatCurrency(ctx.cap),
                })}
              </span>
            ) : null}
          </div>
        </div>
        {roomUnderCap ? (
          <Alert>
            <Lightbulb />
            <AlertDescription>
              {trans("proposals.detail.roomNudge", { cap: formatCurrency(ctx.cap ?? 0) })}
            </AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}

// "The brief, in short": campaign, region, claims, exclusivity.
function BriefCard({ p }: { p: ProposalDetail }) {
  const ctx = p.context;
  const isBrand = p.my_side === "BRAND";
  const rows: [string, string][] = [[trans("proposals.detail.briefCampaign"), p.campaign.title]];
  if (ctx.geographies.length || ctx.languages.length)
    rows.push([
      trans("proposals.detail.briefRegion"),
      [ctx.geographies.join(", "), ctx.languages.join(" or ")].filter(Boolean).join(" · "),
    ]);
  if (ctx.constraints.length)
    rows.push([trans("proposals.detail.briefClaims"), ctx.constraints.join("; ")]);
  if (ctx.exclusivity_days)
    rows.push([
      trans("proposals.detail.exclusivity"),
      trans("proposals.detail.exclusivityValue", {
        days: ctx.exclusivity_days,
        scope: ctx.exclusivity_scope || trans("proposals.detail.competitors"),
      }),
    ]);
  return (
    <Card className={common.cardRoomy}>
      <CardHeader className={styles.briefHead}>
        <CardTitle className={common.cardTitle}>{trans("proposals.detail.briefTitle")}</CardTitle>
        <Link
          to={
            isBrand
              ? paths.dashboard.campaignDetail(p.campaign.id)
              : paths.dashboard.opportunityDetail(p.campaign.id)
          }
          className={buttonVariants({ variant: "ghost", size: "sm" })}
        >
          {trans("proposals.detail.readBrief")}
          <ArrowRight data-icon="inline-end" />
        </Link>
      </CardHeader>
      <CardContent>
        <dl className={styles.facts}>
          {rows.map(([label, value]) => (
            <Fact key={label} label={label} value={value} />
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

// The other side at a glance: the brand for a creator, the creator for a brand.
function PartyCard({ p, other }: { p: ProposalDetail; other: string }) {
  const ctx = p.context;
  const isBrand = p.my_side === "BRAND";
  return (
    <Card className={common.cardRoomy}>
      <CardContent className={common.stackSmall}>
        <div className={styles.party}>
          <span className={styles.avatar} aria-hidden>
            {initials(other)}
          </span>
          <span className={common.textColumn}>
            <strong>{other}</strong>
            <span className={common.hint}>
              {(isBrand
                ? [ctx.creator_city]
                : [
                    ctx.brand_industry,
                    ctx.brand_city,
                    ctx.brand_website?.replace(/^https?:\/\//, ""),
                  ]
              )
                .filter(Boolean)
                .join(" · ")}
            </span>
          </span>
        </div>
        {(isBrand ? ctx.creator_headline : ctx.brand_description) ? (
          <p className={common.mutedText}>
            {isBrand ? ctx.creator_headline : ctx.brand_description}
          </p>
        ) : null}
        <p className={common.rowWrap}>
          {!isBrand && ctx.brand_verified ? (
            <Badge className={common.badgeSuccess}>
              <BadgeCheck data-icon="inline-start" />
              {trans("proposals.detail.verifiedCompany")}
            </Badge>
          ) : null}
          {!isBrand && ctx.payment_terms_days ? (
            <span className={mergeClassProp(common.hint, common.row)}>
              <CalendarClock className={common.iconSmall} aria-hidden />
              {trans("proposals.detail.paysIn", { days: ctx.payment_terms_days })}
            </span>
          ) : null}
          {!isBrand && ctx.brand_contact ? (
            <span className={mergeClassProp(common.hint, common.row)}>
              <User className={common.iconSmall} aria-hidden />
              {ctx.brand_contact}
            </span>
          ) : null}
          {isBrand ? (
            <Link
              to={paths.dashboard.creatorDetailFor(p.creator.id, p.campaign.id)}
              className={common.link}
            >
              {trans("proposals.detail.openProfile")}
            </Link>
          ) : null}
        </p>
      </CardContent>
    </Card>
  );
}

// "Why they picked you": the stored match for this pair, both sides and the evidence rows.
function WhyCard({ p, other }: { p: ProposalDetail; other: string }) {
  const m = p.context.match;
  const isBrand = p.my_side === "BRAND";
  if (!m) return null;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <Sparkles className={common.iconMuted} aria-hidden />
          {trans(isBrand ? "proposals.detail.whyTitleBrand" : "proposals.detail.whyTitle")}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        <div className={styles.whyHead}>
          <MatchBadge value={m.reciprocal} />
          <DualScore
            brand={m.brand_side}
            creator={m.creator_side}
            brandLabel={trans("proposals.detail.forBrand", { name: p.brand.name })}
            creatorLabel={trans(
              isBrand ? "proposals.detail.forCreator" : "proposals.detail.forYou",
            )}
          />
        </div>
        <p className={common.hint}>
          {trans("proposals.detail.whySentence", {
            match: percent(m.reciprocal),
            brand: percent(m.brand_side),
            creator: percent(m.creator_side),
          })}
        </p>
        <ul className={styles.evidence}>
          {m.evidence.map((e) => (
            <li key={`${e.kind}-${e.label}`} className={styles.evidenceRow}>
              <Badge variant="outline">{e.kind}</Badge>
              <span className={common.textColumn}>
                <span>{e.label}</span>
                {e.value_text ? <span className={common.hint}>{e.value_text}</span> : null}
              </span>
            </li>
          ))}
          {m.rank ? (
            <li className={styles.evidenceRow}>
              <Badge variant="outline">{trans("proposals.detail.rank")}</Badge>
              <span>
                {trans("proposals.detail.rankLine", {
                  rank: m.rank,
                  total: m.ranked,
                  name: p.brand.name,
                })}
              </span>
            </li>
          ) : null}
        </ul>
        <p className={common.hint}>{trans("proposals.detail.whyNote", { name: other })}</p>
      </CardContent>
    </Card>
  );
}

// One version in the offer history, with what changed since the one before.
function VersionCard({
  v,
  prev,
  latest,
  mine,
  name,
}: {
  v: ProposalVersion;
  prev: ProposalVersion | null;
  latest: boolean;
  mine: boolean;
  name: string;
}) {
  const delta = prev && prev.amount !== null && v.amount !== null ? v.amount - prev.amount : null;
  const sameDeliverables =
    prev !== null &&
    describeDeliverables(prev.deliverables) === describeDeliverables(v.deliverables);
  const verb = prev ? "countered" : v.created_by_role === "BRAND" ? "offered" : "applied";
  return (
    <li className={mergeClassProp(styles.version, latest && styles.versionLatest)}>
      <div className={styles.versionHead}>
        <span className={styles.avatar} aria-hidden>
          {initials(name)}
        </span>
        <span className={common.textColumn}>
          <span className={common.row}>
            <strong>
              {trans(`proposals.detail.versionLabel.${verb}` as never, {
                n: v.version_no,
                name: mine ? trans("proposals.you") : name,
              })}
            </strong>
            <Badge variant="outline">{trans(`proposals.side.${v.created_by_role}`)}</Badge>
            {latest ? <Badge>{trans("proposals.detail.latest")}</Badge> : null}
          </span>
          <span className={common.hint}>{stamp(v.created_at)}</span>
        </span>
        <span className={styles.versionAmount}>{money(v.amount, v.currency)}</span>
      </div>
      <p className={common.mutedText}>
        {sameDeliverables
          ? trans("proposals.detail.sameDeliverables")
          : describeDeliverables(v.deliverables)}
        {v.message ? ` · “${v.message}”` : ""}
      </p>
      {delta !== null && delta !== 0 ? (
        <span className={common.row}>
          <Badge className={delta > 0 ? common.badgeDestructive : common.badgeSuccess}>
            {delta > 0 ? "+" : "−"}
            {formatCurrency(Math.abs(delta))}
          </Badge>
          {sameDeliverables ? (
            <span className={common.hint}>{trans("proposals.detail.onlyAmount")}</span>
          ) : null}
        </span>
      ) : null}
    </li>
  );
}

// C05 · What accepting commits to, and what happens next.
function AcceptBody({ p, other }: { p: ProposalDetail; other: string }) {
  const ctx = p.context;
  const isBrand = p.my_side === "BRAND";
  const overBudget =
    isBrand && ctx.budget_max !== null && p.amount !== null && p.amount > ctx.budget_max;
  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {trans("proposals.detail.acceptTitle", {
            amount: money(p.amount, p.currency),
            name: other,
          })}
        </AlertDialogTitle>
        <AlertDialogDescription>{trans("proposals.detail.acceptBody")}</AlertDialogDescription>
      </AlertDialogHeader>
      <dl className={styles.facts}>
        <Fact label={trans("proposals.detail.amount")} value={money(p.amount, p.currency)} />
        <Fact
          label={trans("proposals.detail.deliverables")}
          value={describeDeliverables(p.deliverables) || "—"}
        />
        {ctx.starts_on || ctx.ends_on ? (
          <Fact
            label={trans("proposals.detail.window")}
            value={`${shortDate(ctx.starts_on)} – ${shortDate(ctx.ends_on)}`}
          />
        ) : null}
        {ctx.exclusivity_days ? (
          <Fact
            label={trans("proposals.detail.exclusivity")}
            value={trans("proposals.detail.exclusivityValue", {
              days: ctx.exclusivity_days,
              scope: ctx.exclusivity_scope || trans("proposals.detail.competitors"),
            })}
          />
        ) : null}
        {ctx.constraints.length ? (
          <Fact label={trans("proposals.detail.briefClaims")} value={ctx.constraints.join("; ")} />
        ) : null}
        {ctx.payment_terms_days ? (
          <Fact
            label={trans("proposals.detail.payment")}
            value={trans("proposals.detail.paysIn", { days: ctx.payment_terms_days })}
          />
        ) : null}
      </dl>
      {overBudget ? (
        <Alert>
          <AlertDescription>
            {trans("proposals.detail.overBudget", { budget: formatCurrency(ctx.budget_max ?? 0) })}
          </AlertDescription>
        </Alert>
      ) : null}
      <div className={common.stackSmall}>
        <span className={common.eyebrow}>{trans("proposals.detail.next")}</span>
        <ol className={styles.nextSteps}>
          {(["accepted", "collaboration", "agreement", "notified"] as const).map((k) => (
            <li key={k} className={common.row}>
              <Check className={mergeClassProp(common.iconSmall, common.iconSuccess)} aria-hidden />
              {trans(`proposals.detail.nextSteps.${k}`, { name: other })}
            </li>
          ))}
        </ol>
      </div>
    </>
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

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className={common.textColumn}>
      <span className={common.hint}>{label}</span>
      <span className={styles.statValue}>{value}</span>
    </div>
  );
}

export { ProposalDetailPage as Component };
