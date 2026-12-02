import {
  ArrowDownLeft,
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  Bell,
  CalendarClock,
  Check,
  CircleHelp,
  Clock,
  ExternalLink,
  FileCheck,
  FilePen,
  Handshake,
  History,
  Lightbulb,
  Lock,
  type LucideIcon,
  Pencil,
  Repeat,
  Sparkles,
  TriangleAlert,
  Undo2,
  User,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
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
import { adjustmentLabel, coveredByBundle, signedRupees } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { Trans, trans } from "@/i18n";
import { Platform } from "@/services/Creators/types";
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

function platformOf(value: string | null | undefined): Platform | null {
  return value && (Object.values(Platform) as string[]).includes(value)
    ? (value as Platform)
    : null;
}

// "2 versions · 1 round" under "Offer history".
function historyCount(versions: number) {
  const rounds = Math.max(0, versions - 1);
  return [
    versions === 1
      ? trans("proposals.detail.versionsOne")
      : trans("proposals.detail.versions", { n: versions }),
    rounds === 0
      ? trans("proposals.detail.roundsNone")
      : rounds === 1
        ? trans("proposals.detail.roundsOne")
        : trans("proposals.detail.roundsMany", { rounds }),
  ].join(" · ");
}

// The page for one proposal. A different id is a different proposal, so the view starts again
// instead of showing the one that was open before (links from notifications and search).
export function ProposalDetailPage() {
  const { id = "" } = useParams();
  return <ProposalDetailView key={id} id={id} />;
}

// C02 · An invitation (or application) arrives, and C04 · the negotiation thread, with the
// C05 accept dialog. The first offer, not yet answered, reads as an invitation: the offer next
// to the creator's own card, the message, the brief and why they were picked; whoever received
// it can accept, counter or decline, whoever sent it can withdraw. After the first counter it
// reads as a thread: every version kept, the messages, the current terms and only the moves
// open to me.
function ProposalDetailView({ id }: { id: string }) {
  const { navigateTo } = useAppNavigate();
  const [params, setParams] = useSearchParams();
  const [composer, setComposer] = useState(false);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [changed, setChanged] = useState(false);
  const [data, setData] = useState<ProposalDetail>();
  const composerRef = useRef<HTMLDivElement>(null);
  const load = useApi((signal) => proposalService.get(signal, id), {
    immediate: true,
    onSuccess: setData,
  });
  const act = useApi(
    async (signal, action: Action, body?: string) => {
      if (action === "counter")
        return proposalService.counter(signal, id, {
          amount: amount ? Number(amount) : null,
          // Always this counter's own note; an empty one must not repeat the earlier message.
          message: note.trim(),
        });
      if (action === "message") return proposalService.message(signal, id, body ?? "");
      // C05: accepting also drafts agreement v1 on the server, in the same transaction, so the
      // next screen is the agreement (C06).
      return proposalService[action](signal, id);
    },
    {
      onSuccess: (next) => {
        if (confirm === "accept" && next.collaboration_id) {
          navigateTo(paths.dashboard.collaborationDetail(next.collaboration_id));
          return;
        }
        setData(next);
        setComposer(false);
        setConfirm(null);
        setChanged(false);
        setAmount("");
        setNote("");
      },
      // 409: the other side moved first (or a second click). Show what is true now.
      onError: (error) => {
        if (error.status !== 409) return;
        setChanged(true);
        void load.execute();
      },
    },
  );

  // E06 "Accept / Counter / Decline" open this page straight on that move (?move=…).
  const move = params.get("move");
  useEffect(() => {
    if (!data || !move) return;
    if (move === "accept" && data.permissions.can_accept) setConfirm("accept");
    else if (move === "decline" && data.permissions.can_reject) setConfirm("reject");
    else if (move === "counter" && data.permissions.can_counter) {
      setAmount(data.amount !== null ? String(data.amount) : "");
      setComposer(true);
    }
    setParams({}, { replace: true });
  }, [data, move, setParams]);

  useEffect(() => {
    if (composer) composerRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [composer]);

  if (load.error) return <ErrorScreen error={load.error} onRetry={() => void load.execute()} />;
  if (!data) return <PageLoader />;
  const p = data;
  const ctx = p.context;
  const perms = p.permissions;
  const isBrand = p.my_side === "BRAND";
  const other = isBrand ? p.creator.name : p.brand.name;
  const open = perms.can_counter;
  const state = proposalState(p);
  // The first offer, not yet answered: C02 for whoever received it, its mirror for the sender.
  const invitation = open && p.versions.length <= 1;
  const sentByMe = invitation && p.waiting_on === "THEM";
  const latest = p.versions[p.versions.length - 1];
  const first = p.versions[0];
  const card = ctx.card_total;
  const counterAtCard = !isBrand && card !== null && (p.amount === null || card > p.amount);
  const campaignPath = isBrand
    ? paths.dashboard.campaignDetail(p.campaign.id)
    : paths.dashboard.opportunityDetail(p.campaign.id, p.creator.id);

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
        p.versions.length === 1
          ? trans("proposals.detail.versionsOne")
          : trans("proposals.detail.versions", { n: p.versions.length }),
        trans("proposals.detail.updated", { when: timeAgo(p.updated_at) }),
      ];

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={
              invitation
                ? [
                    { label: trans("proposals.title"), to: paths.dashboard.proposals },
                    {
                      label: sentByMe
                        ? trans(`proposals.detail.crumbSent.${p.initiated_by}`)
                        : trans(`proposals.detail.crumb.${p.initiated_by}`),
                    },
                  ]
                : isBrand
                  ? [
                      { label: trans("proposals.title"), to: paths.dashboard.proposals },
                      {
                        label: p.campaign.title,
                        to: paths.dashboard.proposalsFor(p.campaign.id),
                      },
                      { label: other },
                    ]
                  : [
                      { label: trans("proposals.title"), to: paths.dashboard.proposals },
                      { label: p.campaign.title },
                    ]
            }
          />
          <h1 className={styles.titleLine}>
            {title}
            {invitation ? (
              <Badge variant="secondary">
                {p.box === "incoming" ? (
                  <ArrowDownLeft data-icon="inline-start" />
                ) : (
                  <ArrowUpRight data-icon="inline-start" />
                )}
                {trans(`proposals.detail.kind.${p.initiated_by}`)}
              </Badge>
            ) : null}
            {!invitation || sentByMe ? (
              <Badge
                variant={stateBadgeClass(state) ? undefined : "outline"}
                className={stateBadgeClass(state)}
              >
                {trans(`proposals.state.${state}`)}
              </Badge>
            ) : null}
          </h1>
          <p className={common.pageDescription}>{subtitle.join(" · ")}</p>
        </div>
        <Link to={campaignPath} className={buttonVariants({ variant: "outline" })}>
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
                      {trans(
                        sentByMe ? "proposals.detail.yourMessage" : "proposals.detail.theirMessage",
                      )}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className={styles.messageBlock}>
                    <span className={styles.avatar} aria-hidden>
                      {initials(sentByMe ? (isBrand ? p.brand.name : p.creator.name) : other)}
                    </span>
                    <div className={common.stackSmall}>
                      <span className={common.rowWrap}>
                        <strong>
                          {sentByMe
                            ? trans("proposals.you")
                            : isBrand
                              ? other
                              : ctx.brand_contact || other}
                        </strong>
                        <span className={common.hint}>
                          {isBrand || sentByMe ? "" : `${other} · `}
                          {stamp(p.created_at)}
                        </span>
                      </span>
                      <blockquote className={styles.messageQuote}>{p.message}</blockquote>
                      {p.ai_assisted ? (
                        <span className={common.rowWrap}>
                          <Badge variant="secondary">
                            <Sparkles data-icon="inline-start" />
                            {trans("proposals.detail.aiDraft")}
                          </Badge>
                          {sentByMe ? null : (
                            <span className={common.hint}>
                              {trans("proposals.detail.aiDisclosed", { name: other })}
                            </span>
                          )}
                        </span>
                      ) : null}
                    </div>
                  </CardContent>
                </Card>
              ) : null}
              <BriefCard p={p} />
              {sentByMe ? (
                <div className={styles.actionBar}>
                  {perms.can_withdraw ? (
                    <Button
                      type="button"
                      variant="ghost"
                      className={styles.dangerAction}
                      onClick={() => setConfirm("withdraw")}
                    >
                      <Undo2 data-icon="inline-start" />
                      {trans(`proposals.detail.withdrawFirst.${p.my_side}`)}
                    </Button>
                  ) : (
                    <span />
                  )}
                  <div className={common.rowWrap}>
                    <span className={mergeClassProp(common.hint, common.row)}>
                      <Clock className={common.iconSmall} aria-hidden />
                      {trans("proposals.detail.waitingTitle", { name: other })}
                    </span>
                    <Button type="button" variant="outline" onClick={() => openCounter(p.amount)}>
                      <Pencil data-icon="inline-start" />
                      {trans("proposals.detail.reviseFirst")}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className={styles.actionBar}>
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
                      onClick={() => openCounter(counterAtCard ? card : p.amount)}
                    >
                      <Repeat data-icon="inline-start" />
                      {counterAtCard
                        ? trans("proposals.detail.counterAt", { amount: money(card, p.currency) })
                        : trans("proposals.detail.counter")}
                    </Button>
                  </div>
                </div>
              )}
            </>
          ) : (
            <>
              <Card className={common.cardRoomy}>
                <CardHeader>
                  <CardTitle className={common.cardTitle}>
                    {trans("proposals.detail.history")}
                  </CardTitle>
                  <CardDescription>{historyCount(p.versions.length)}</CardDescription>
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
                        contact={v.created_by_role === "BRAND" ? ctx.brand_contact : null}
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

          {changed && confirm === null ? (
            <Alert>
              <TriangleAlert />
              <AlertDescription>{trans("proposals.detail.changed")}</AlertDescription>
            </Alert>
          ) : null}
          {composer ? (
            <div ref={composerRef}>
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
            </div>
          ) : null}
          {act.error && confirm === null ? (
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
              {sentByMe ? (
                <Card className={common.cardCompact}>
                  <CardContent className={styles.note}>
                    <Clock className={common.iconMuted} aria-hidden />
                    <span className={common.stackSmall}>
                      <strong>{trans("proposals.detail.waitingTitle", { name: other })}</strong>
                      <span className={common.hint}>
                        {trans(`proposals.detail.waitingBody.${p.my_side}`, { name: other })}
                      </span>
                    </span>
                  </CardContent>
                </Card>
              ) : null}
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
                      : p.status === "ACCEPTED"
                        ? trans("proposals.detail.acceptedTitle")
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
                      <p className={common.hint}>
                        {p.status === "ACCEPTED" && p.collaboration_id
                          ? trans("proposals.detail.acceptedBody")
                          : trans("proposals.detail.closed")}
                      </p>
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
                      if (h >= 48)
                        return trans("proposals.detail.daysHours", {
                          d: Math.floor(h / 24),
                          h: Math.round(h % 24),
                        });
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
            <AcceptBody p={p} other={other} changed={changed} />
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
            <AlertDialogCancel>
              {confirm === "accept"
                ? trans("proposals.detail.backToThread")
                : trans("proposals.detail.back")}
            </AlertDialogCancel>
            <Button
              type="button"
              variant={confirm === "accept" ? "default" : "destructive"}
              disabled={
                act.isLoading ||
                (confirm === "accept" && (!perms.can_accept || overBudget(p))) ||
                (confirm === "reject" && !perms.can_reject) ||
                (confirm === "withdraw" && !perms.can_withdraw)
              }
              onClick={() => confirm && void act.execute(confirm)}
            >
              {act.isLoading ? (
                <Spinner data-icon="inline-start" />
              ) : confirm === "accept" ? (
                <Check data-icon="inline-start" />
              ) : null}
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

// "Their offer": each deliverable at the creator's own card, then her bundle / minimum as rows of
// their own and the card total, so the table adds up to "card for this bundle" on both sides.
function OfferCard({ p, other }: { p: ProposalDetail; other: string }) {
  const ctx = p.context;
  const adjustments = ctx.card_adjustments ?? [];
  const inBundle = coveredByBundle(adjustments);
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
          {trans(
            p.last_actor === p.my_side
              ? "proposals.detail.offerTitleMine"
              : isBrand
                ? "proposals.detail.offerTitleBrand"
                : "proposals.detail.offerTitle",
          )}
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
        {ctx.card_lines.length ? (
          <div className={styles.lines} role="table">
            <div className={mergeClassProp(styles.line, styles.lineHead)} role="row">
              <span role="columnheader">{trans("proposals.detail.deliverable")}</span>
              <span role="columnheader">{trans("proposals.detail.qty")}</span>
              <span role="columnheader" className={styles.right}>
                {trans(isBrand ? "proposals.detail.theirCard" : "proposals.detail.yourCard")}
              </span>
            </div>
            {ctx.card_lines.map((line, i) => {
              const platform = platformOf(line.platform ?? line.content_type.split("_")[0]);
              return (
                <div key={`${line.content_type}-${i}`} className={styles.line} role="row">
                  <span role="cell" className={common.row}>
                    {platform ? (
                      <PlatformIcon platform={platform} variant="tile" size="sm" />
                    ) : null}
                    <strong>{deliverableLabel(line.content_type)}</strong>
                  </span>
                  <span role="cell" className={common.numeric}>
                    {line.quantity}
                  </span>
                  <span role="cell" className={mergeClassProp(common.numeric, styles.right)}>
                    {line.line_total !== null
                      ? formatCurrency(line.line_total)
                      : inBundle
                        ? trans("matching.card.inBundle")
                        : trans("proposals.detail.notOnCard")}
                    {line.quantity > 1 && line.unit_rate !== null ? (
                      <span className={common.hint}>
                        {" "}
                        ({line.quantity} × {formatCurrency(line.unit_rate)})
                      </span>
                    ) : null}
                  </span>
                </div>
              );
            })}
            {adjustments.map((adjustment) => (
              <div
                key={`${adjustment.kind}-${adjustment.label ?? ""}`}
                className={mergeClassProp(styles.line, styles.lineAdjustment)}
                role="row"
              >
                <span role="cell">{adjustmentLabel(adjustment)}</span>
                <span role="cell" />
                <span role="cell" className={mergeClassProp(common.numeric, styles.right)}>
                  {signedRupees(adjustment.amount)}
                </span>
              </div>
            ))}
            {adjustments.length ? (
              <div className={mergeClassProp(styles.line, styles.lineTotal)} role="row">
                <span role="cell">{trans("matching.card.total")}</span>
                <span role="cell" />
                <span role="cell" className={mergeClassProp(common.numeric, styles.right)}>
                  {money(ctx.card_total, p.currency)}
                </span>
              </div>
            ) : null}
          </div>
        ) : null}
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
                  {trans(
                    `proposals.detail.${gap < 0 ? "below" : "above"}${isBrand ? "Card" : "YourCard"}`,
                  )}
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
              : paths.dashboard.opportunityDetail(p.campaign.id, p.creator.id)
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

// One stored reason in words: "Budget · Budget headroom · quote ₹25,000" instead of the
// feature's code name. Names come from the discovery screens' own list.
function evidenceRow(e: { kind: string; label: string; value_text: string | null }) {
  const kind =
    e.kind === "METRIC"
      ? "audience"
      : e.kind === "SEMANTIC"
        ? "topics"
        : e.label === "budget_headroom"
          ? "budget"
          : "profile";
  const key = `discovery.features.${e.label}`;
  const named = trans(key as never);
  const quote = Number((e.value_text ?? "").replace(/^quote\s*/, ""));
  return {
    kind: trans(`discovery.why.evidenceKind.${kind}`),
    label: named && named !== key ? named : e.label.replace(/_/g, " "),
    detail:
      e.label === "budget_headroom" && Number.isFinite(quote) && quote > 0
        ? formatCurrency(quote)
        : e.value_text,
  };
}

// "Why they picked you": the stored match for this pair, both sides and the evidence rows.
function WhyCard({ p, other }: { p: ProposalDetail; other: string }) {
  const m = p.context.match;
  const isBrand = p.my_side === "BRAND";
  if (!m)
    return (
      <Card className={common.cardRoomy}>
        <CardHeader>
          <CardTitle className={common.cardTitleWithIcon}>
            <Sparkles className={common.iconMuted} aria-hidden />
            {trans(isBrand ? "proposals.detail.whyTitleBrand" : "proposals.detail.whyTitle")}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className={common.hint}>{trans("proposals.detail.whyNone")}</p>
        </CardContent>
      </Card>
    );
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
          {m.evidence.map((e) => {
            const row = evidenceRow(e);
            return (
              <li key={`${e.kind}-${e.label}`} className={styles.evidenceRow}>
                <Badge variant="outline">{row.kind}</Badge>
                <span className={common.textColumn}>
                  <span>{row.label}</span>
                  {row.detail ? <span className={common.hint}>{row.detail}</span> : null}
                </span>
              </li>
            );
          })}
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
  contact,
}: {
  v: ProposalVersion;
  prev: ProposalVersion | null;
  latest: boolean;
  mine: boolean;
  name: string;
  /** The person behind a brand's version, when the brand profile names one. */
  contact: string | null;
}) {
  const delta = prev && prev.amount !== null && v.amount !== null ? v.amount - prev.amount : null;
  const sameDeliverables =
    prev !== null &&
    describeDeliverables(prev.deliverables) === describeDeliverables(v.deliverables);
  const verb = prev ? "countered" : v.created_by_role === "BRAND" ? "offered" : "applied";
  const summary = [
    sameDeliverables
      ? trans("proposals.detail.sameDeliverables")
      : describeDeliverables(v.deliverables),
    v.message ? `“${v.message}”` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className={mergeClassProp(styles.version, latest && styles.versionLatest)}>
      <div className={styles.versionHead}>
        <span className={styles.avatar} aria-hidden>
          {initials(name)}
        </span>
        <span className={common.textColumn}>
          <span className={common.rowWrap}>
            <strong>
              {trans(`proposals.detail.versionLabel.${verb}` as never, {
                n: v.version_no,
                name: mine ? trans("proposals.you") : name,
              })}
            </strong>
            <Badge variant="outline">{trans(`proposals.side.${v.created_by_role}`)}</Badge>
            {latest ? <Badge>{trans("proposals.detail.latest")}</Badge> : null}
          </span>
          <span className={common.hint}>
            {[stamp(v.created_at), contact].filter(Boolean).join(" · ")}
          </span>
        </span>
        <span className={styles.versionAmount}>{money(v.amount, v.currency)}</span>
      </div>
      {summary ? <p className={common.mutedText}>{summary}</p> : null}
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

// More than the whole campaign budget: the brand cannot accept it (C05 "budget exceeded").
function overBudget(p: ProposalDetail) {
  const budget = p.context.budget_max;
  return p.my_side === "BRAND" && budget !== null && p.amount !== null && p.amount > budget;
}

type NextStep = "accepted" | "collaboration" | "agreement" | "notified";
const NEXT_STEPS: [key: NextStep, icon: LucideIcon][] = [
  ["accepted", FileCheck],
  ["collaboration", Handshake],
  ["agreement", FilePen],
  ["notified", Bell],
];

// C05 · What accepting commits to, and what this one click does.
function AcceptBody({ p, other, changed }: { p: ProposalDetail; other: string; changed: boolean }) {
  const ctx = p.context;
  const isBrand = p.my_side === "BRAND";
  const amount = money(p.amount, p.currency);
  const scope = ctx.exclusivity_scope || trans("proposals.detail.competitors");
  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {trans("proposals.detail.acceptTitle", { amount, name: other })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {trans("proposals.detail.acceptBody", {
            campaign: p.campaign.title,
            n: p.current_version,
          })}
        </AlertDialogDescription>
      </AlertDialogHeader>
      {changed ? (
        <Alert>
          <TriangleAlert />
          <AlertDescription>{trans("proposals.detail.changed")}</AlertDescription>
        </Alert>
      ) : null}
      <div className={common.stackSmall}>
        <span className={common.eyebrow}>{trans("proposals.detail.agreeingTo")}</span>
        <dl className={mergeClassProp(styles.facts, styles.agreed)}>
          <Fact
            label={trans("proposals.detail.deliverables")}
            value={describeDeliverables(p.deliverables) || "—"}
          />
          <Fact
            label={trans("proposals.detail.amount")}
            value={
              p.amount === null
                ? "—"
                : trans("proposals.detail.amountLine", {
                    amount,
                    model: p.collaboration_model.toLowerCase(),
                    currency: p.currency,
                  })
            }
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
              value={trans("proposals.detail.exclusivityAfter", {
                days: ctx.exclusivity_days,
                scope,
              })}
            />
          ) : null}
          {ctx.constraints.length ? (
            <Fact
              label={trans("proposals.detail.briefClaims")}
              value={ctx.constraints.join("; ")}
            />
          ) : null}
          {ctx.payment_terms_days ? (
            <Fact
              label={trans("proposals.detail.payment")}
              value={trans(`proposals.detail.paymentValue.${p.my_side}`, {
                days: ctx.payment_terms_days,
                name: other,
              })}
            />
          ) : null}
        </dl>
      </div>
      {overBudget(p) ? (
        <Alert variant="destructive">
          <TriangleAlert />
          <AlertDescription>
            {trans("proposals.detail.overBudget", { budget: formatCurrency(ctx.budget_max ?? 0) })}
          </AlertDescription>
        </Alert>
      ) : (
        <Alert className={styles.undoAlert}>
          <TriangleAlert />
          <AlertTitle>{trans("proposals.detail.undoTitle")}</AlertTitle>
          <AlertDescription>
            {[
              isBrand
                ? ctx.budget_max !== null
                  ? trans("proposals.detail.commit.brandBudget", {
                      amount,
                      budget: formatCurrency(ctx.budget_max),
                    })
                  : trans("proposals.detail.commit.brand", { amount })
                : trans("proposals.detail.commit.creator", { amount }),
              ctx.exclusivity_days
                ? trans(`proposals.detail.hold.${p.my_side}`, {
                    name: other,
                    days: ctx.exclusivity_days,
                  })
                : "",
              trans("proposals.detail.undoTail"),
            ]
              .filter(Boolean)
              .join(" ")}
          </AlertDescription>
        </Alert>
      )}
      <div className={common.stackSmall}>
        <span className={common.eyebrow}>{trans("proposals.detail.next")}</span>
        <ol className={styles.nextSteps}>
          {NEXT_STEPS.map(([key, Icon]) => (
            <li key={key} className={styles.nextStep}>
              <Icon className={mergeClassProp(common.iconSmall, common.iconSuccess)} aria-hidden />
              <span>
                <Trans
                  k={`proposals.detail.nextSteps.${key}`}
                  values={{
                    name: other,
                    n: p.current_version,
                    amount,
                    b: (text) => <strong>{text}</strong>,
                  }}
                />
              </span>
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
