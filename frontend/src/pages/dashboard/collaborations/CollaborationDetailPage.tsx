import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  CalendarDays,
  Check,
  CircleDot,
  Clock,
  FileText,
  Flag,
  GitBranch,
  Pencil,
  Printer,
  Sparkles,
  Wallet,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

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
import { Progress } from "@/components/ui/progress";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import { Platform } from "@/services/Creators/types";
import type {
  Agreement,
  ClauseSource,
  CollaborationDetail,
  CollaborationStatus,
} from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { plural } from "@/utils/plural";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { initials } from "../campaigns/discovery/format";
import { deliverableLabel } from "../proposals/deliverables";
import { statusBadgeClass } from "../proposals/statusBadge";
import { ThreadCard } from "../proposals/ThreadCard";
import styles from "./CollaborationDetailPage.module.scss";
import { DeliveredView } from "./DeliveredView";

type Action = "advance" | "cancel" | "paid" | "draft" | "approve" | "message";

// How far the work has gone, and which of draft / approved / live each stage has reached.
const PROGRESS: Record<CollaborationStatus, number> = {
  ACTIVE: 0,
  IN_PRODUCTION: 0,
  IN_REVIEW: 1,
  COMPLETED: 3,
  CANCELLED: 0,
};
const STAGES = ["draft", "approved", "live"] as const;
const THREAD_INPUT = "collaboration-reply";

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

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

function daysLeft(iso: string | null): number | null {
  if (!iso) return null;
  return Math.ceil((Date.parse(iso) - Date.now()) / 86_400_000);
}

function platformOf(platform: string | null | undefined): Platform | null {
  return platform && (Object.values(Platform) as string[]).includes(platform)
    ? (platform as Platform)
    : null;
}

// C06 · Agreement (review before you approve) and C07 · Active workspace (C08 once delivered).
// Until both sides approve the agreement the page is the agreement: every clause with where it
// came from. After that it is the workspace: deliverables, the thread, the terms that bind.
export function CollaborationDetailPage() {
  const { id = "" } = useParams();
  // Keyed by the id: opening another collaboration from here loads it, not the one before.
  return <CollaborationDetail key={id} id={id} />;
}

function CollaborationDetail({ id }: { id: string }) {
  const [data, setData] = useState<CollaborationDetail>();
  const [showAgreement, setShowAgreement] = useState(false);
  const [seed, setSeed] = useState({ text: "", n: 0 });
  const [confirmCancel, setConfirmCancel] = useState(false);
  const load = useApi((signal) => proposalService.collaboration(signal, id), {
    immediate: true,
    onSuccess: setData,
  });
  const act = useApi(
    (signal, action: Action, body?: string) => {
      switch (action) {
        case "advance":
          return proposalService.updateCollaboration(signal, id, {
            status: data?.permissions.next_status ?? null,
          });
        case "cancel":
          return proposalService.updateCollaboration(signal, id, { status: "CANCELLED" });
        case "paid":
          return proposalService.updateCollaboration(signal, id, { paid: true });
        case "draft":
          return proposalService.draftAgreement(signal, id);
        case "approve":
          return proposalService.approveAgreement(signal, id);
        default:
          return proposalService.collaborationMessage(signal, id, body ?? "");
      }
    },
    {
      onSuccess: (next) => {
        setData(next);
        setConfirmCancel(false);
      },
    },
  );

  if (load.error) return <ErrorScreen error={load.error} onRetry={() => void load.execute()} />;
  if (!data) return <PageLoader />;
  const c = data;
  const isBrand = c.my_side === "BRAND";
  const other = isBrand ? c.creator.name : c.brand.name;
  const agreement = c.agreement;
  const bothApproved = Boolean(agreement?.brand_approved_at && agreement?.creator_approved_at);
  const agreementView = !bothApproved || showAgreement;

  const seedThread = (text: string) => {
    setSeed((s) => ({ text, n: s.n + 1 }));
    window.setTimeout(() => document.getElementById(THREAD_INPUT)?.focus(), 0);
  };

  const thread = (
    <ThreadCard
      key={seed.n}
      messages={c.messages}
      mySide={c.my_side}
      otherName={other}
      sending={act.isLoading}
      onSend={(body) => act.execute("message", body)}
      inputId={THREAD_INPUT}
      initialBody={seed.text}
      title={trans("collaborations.thread.title")}
      description={trans("collaborations.thread.body")}
      placeholder={trans("collaborations.thread.message", { name: other })}
    />
  );
  const failed = act.error ? (
    <Alert variant="destructive">
      <AlertDescription>{act.error.message}</AlertDescription>
    </Alert>
  ) : null;
  const workspaceView = !agreementView && c.status !== "COMPLETED";

  return (
    <section className={styles.root}>
      {agreementView ? (
        <AgreementView
          c={c}
          agreement={agreement}
          other={other}
          busy={act.isLoading}
          onApprove={() => void act.execute("approve")}
          onDraft={() => void act.execute("draft")}
          onRequestChange={() => seedThread(trans("collaborations.agreement.changeSeed"))}
          onBack={bothApproved ? () => setShowAgreement(false) : undefined}
        />
      ) : c.status === "COMPLETED" ? (
        <DeliveredView
          c={c}
          other={other}
          busy={act.isLoading}
          onPaid={() => void act.execute("paid")}
          onUpdate={setData}
          onShowAgreement={() => setShowAgreement(true)}
          onSeed={seedThread}
        />
      ) : (
        <Workspace
          c={c}
          other={other}
          busy={act.isLoading}
          onAdvance={() => void act.execute("advance")}
          onPaid={() => void act.execute("paid")}
          onCancel={() => setConfirmCancel(true)}
          onShowAgreement={() => setShowAgreement(true)}
          onSeed={seedThread}
          thread={
            <>
              {failed}
              {thread}
            </>
          }
        />
      )}
      {workspaceView ? null : (
        <>
          {failed}
          <div className={styles.threadRow}>{thread}</div>
        </>
      )}

      <AlertDialog open={confirmCancel} onOpenChange={setConfirmCancel}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{trans("collaborations.workspace.cancelTitle")}</AlertDialogTitle>
            <AlertDialogDescription>
              {trans("collaborations.workspace.cancelBody", { name: other })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{trans("proposals.detail.back")}</AlertDialogCancel>
            <Button
              type="button"
              variant="destructive"
              disabled={act.isLoading}
              onClick={() => void act.execute("cancel")}
            >
              {act.isLoading ? <Spinner data-icon="inline-start" /> : null}
              {trans("collaborations.workspace.cancel")}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

function SourceChip({ source }: { source: ClauseSource }) {
  const Icon =
    source.kind === "PROPOSAL"
      ? GitBranch
      : source.kind === "GUIDELINE"
        ? BookOpen
        : source.flagged
          ? AlertTriangle
          : CircleDot;
  return (
    <Badge
      variant="outline"
      className={mergeClassProp(
        styles.chip,
        source.kind === "PROPOSAL" && styles.chipProposal,
        source.kind === "GUIDELINE" && styles.chipGuideline,
        source.flagged && styles.chipFlagged,
      )}
    >
      <Icon data-icon="inline-start" />
      {source.label}
    </Badge>
  );
}

// C06 · The agreement, clause by clause, with approvals and the source summary.
function AgreementView({
  c,
  agreement,
  other,
  busy,
  onApprove,
  onDraft,
  onRequestChange,
  onBack,
}: {
  c: CollaborationDetail;
  agreement: Agreement | null;
  other: string;
  busy: boolean;
  onApprove: () => void;
  onDraft: () => void;
  onRequestChange: () => void;
  onBack?: () => void;
}) {
  const isBrand = c.my_side === "BRAND";
  const perms = c.permissions;
  const mineApproved = agreement
    ? Boolean(isBrand ? agreement.brand_approved_at : agreement.creator_approved_at)
    : false;
  const bothApproved = Boolean(agreement?.brand_approved_at && agreement?.creator_approved_at);
  const flagged = agreement?.clauses.filter((cl) => cl.sources.some((s) => s.flagged)) ?? [];
  const counts = { PROPOSAL: 0, GUIDELINE: 0, PROFILE: 0, TEMPLATE: 0 };
  for (const cl of agreement?.clauses ?? []) {
    const kinds = new Set(cl.sources.map((s) => s.kind));
    for (const k of kinds) counts[k] += 1;
  }
  const badge = bothApproved
    ? { cls: common.badgeSuccess, text: trans("collaborations.agreement.approvedBoth") }
    : mineApproved
      ? {
          cls: common.badgeWarning,
          text: trans("collaborations.agreement.awaitingThem", { name: other }),
        }
      : { cls: common.badgeWarning, text: trans("collaborations.agreement.awaitingYou") };

  return (
    <>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("collaborations.title"), to: paths.dashboard.collaborations },
              { label: c.campaign.title },
              {
                label: agreement
                  ? trans("collaborations.agreement.crumb", { n: agreement.version })
                  : trans("collaborations.agreement.crumbNone"),
              },
            ]}
          />
          <h1 className={styles.titleLine}>
            {bothApproved
              ? trans("collaborations.agreement.titleSigned")
              : trans("collaborations.agreement.title")}
            {agreement ? (
              <Badge className={badge.cls}>
                <Clock data-icon="inline-start" />
                {badge.text}
              </Badge>
            ) : null}
          </h1>
          <p className={common.pageDescription}>
            {trans("collaborations.agreement.subtitle", { brand: c.brand.name })}
          </p>
        </div>
        <div className={common.rowWrap}>
          {onBack ? (
            <Button type="button" variant="ghost" onClick={onBack}>
              {trans("collaborations.agreement.backToWorkspace")}
            </Button>
          ) : null}
          {agreement ? (
            <Button type="button" variant="outline" onClick={() => window.print()}>
              <Printer data-icon="inline-start" />
              {trans("collaborations.agreement.print")}
            </Button>
          ) : null}
        </div>
      </header>

      <div className={styles.columns}>
        <Card className={styles.document}>
          {agreement ? (
            <>
              <CardHeader className={styles.documentHead}>
                <div className={common.rowBetween}>
                  <span className={common.rowWrap}>
                    <Badge variant="secondary">
                      {agreement.generated_by === "AI_DRAFT" ? (
                        <Sparkles data-icon="inline-start" />
                      ) : null}
                      {trans(`collaborations.generatedBy.${agreement.generated_by}` as never) ||
                        agreement.generated_by}
                    </Badge>
                    <Badge variant="outline">
                      {trans("collaborations.agreement.version", { n: agreement.version })}
                    </Badge>
                  </span>
                  <span className={common.hint}>
                    {trans("collaborations.agreement.drafted", {
                      when: stamp(agreement.created_at),
                    })}
                  </span>
                </div>
                <CardTitle className={styles.documentTitle}>
                  {trans("collaborations.agreement.documentTitle", {
                    brand: c.brand.name,
                    creator: c.creator.name,
                  })}
                </CardTitle>
                <CardDescription>
                  {c.campaign.title}
                  {c.agreed_amount !== null
                    ? ` · ${formatCurrency(c.agreed_amount, c.currency)}`
                    : ""}
                </CardDescription>
              </CardHeader>
              <CardContent>
                {agreement.clauses.length ? (
                  <ol className={styles.clauses}>
                    {agreement.clauses.map((cl) => {
                      const isFlagged = cl.sources.some((s) => s.flagged);
                      return (
                        <li
                          key={cl.number}
                          className={mergeClassProp(
                            styles.clause,
                            isFlagged && styles.clauseFlagged,
                          )}
                        >
                          <span className={styles.clauseNumber}>{cl.number}.</span>
                          <div className={common.stackSmall}>
                            <p>
                              <strong>{cl.title}.</strong> {cl.text}
                            </p>
                            <span className={common.rowWrap}>
                              {cl.sources.map((s) => (
                                <SourceChip key={s.label} source={s} />
                              ))}
                            </span>
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                ) : (
                  <pre className={styles.plainText}>{agreement.draft_text}</pre>
                )}
              </CardContent>
            </>
          ) : (
            <CardContent className={styles.emptyDocument}>
              <FileText className={common.iconLarge} aria-hidden />
              <p className={common.mutedText}>{trans("collaborations.agreement.none")}</p>
              {perms.can_draft_agreement ? (
                <Button type="button" onClick={onDraft} disabled={busy}>
                  {busy ? (
                    <Spinner data-icon="inline-start" />
                  ) : (
                    <Sparkles data-icon="inline-start" />
                  )}
                  {trans("collaborations.agreement.draft")}
                </Button>
              ) : null}
            </CardContent>
          )}
        </Card>

        {agreement ? (
          <aside className={common.stack}>
            {flagged.length && !bothApproved ? (
              <Alert className={styles.flagAlert}>
                <AlertTriangle />
                <AlertTitle>
                  {trans("collaborations.agreement.flaggedTitle", {
                    list: flagged.map((cl) => cl.number).join(", "),
                  })}
                </AlertTitle>
                <AlertDescription>{trans("collaborations.agreement.flaggedBody")}</AlertDescription>
              </Alert>
            ) : null}

            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("collaborations.agreement.approvals")}
                </CardTitle>
                <CardDescription>{trans("collaborations.agreement.bothRequired")}</CardDescription>
              </CardHeader>
              <CardContent className={common.stackSmall}>
                <ApprovalRow name={c.brand.name} you={isBrand} at={agreement.brand_approved_at} />
                <ApprovalRow
                  name={c.creator.name}
                  you={!isBrand}
                  at={agreement.creator_approved_at}
                />
                <p className={common.hint}>{trans("collaborations.agreement.approvalsNote")}</p>
              </CardContent>
            </Card>

            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("collaborations.agreement.sourcesTitle")}
                </CardTitle>
              </CardHeader>
              <CardContent className={common.stackSmall}>
                {(["PROPOSAL", "GUIDELINE", "PROFILE", "TEMPLATE"] as const)
                  .filter((k) => counts[k])
                  .map((k) => (
                    <p key={k} className={common.rowBetween}>
                      <SourceChip
                        source={{
                          kind: k,
                          label: trans(`collaborations.agreement.sourceKinds.${k}`),
                          flagged: k === "TEMPLATE",
                        }}
                      />
                      <span className={common.numeric}>
                        {plural(counts[k], "collaborations.agreement.clauseCountOne", "collaborations.agreement.clauseCount")}
                      </span>
                    </p>
                  ))}
                <p className={common.hint}>{trans("collaborations.agreement.sourcesNote")}</p>
              </CardContent>
            </Card>

            {!bothApproved ? (
              <div className={styles.approveActions}>
                {perms.can_approve_agreement && !mineApproved ? (
                  <Button type="button" size="lg" onClick={onApprove} disabled={busy}>
                    {busy ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <Check data-icon="inline-start" />
                    )}
                    {trans("collaborations.agreement.approve")}
                  </Button>
                ) : null}
                <Button type="button" variant="outline" onClick={onRequestChange}>
                  <Pencil data-icon="inline-start" />
                  {trans("collaborations.agreement.requestChange")}
                </Button>
                {perms.can_draft_agreement ? (
                  <Button type="button" variant="ghost" onClick={onDraft} disabled={busy}>
                    {trans("collaborations.agreement.redraft", { n: agreement.version + 1 })}
                  </Button>
                ) : null}
              </div>
            ) : null}
          </aside>
        ) : null}
      </div>
    </>
  );
}

function ApprovalRow({ name, you, at }: { name: string; you: boolean; at: string | null }) {
  return (
    <div className={styles.approval}>
      <span className={styles.avatar} aria-hidden>
        {initials(name)}
      </span>
      <span className={common.textColumn}>
        <strong>{name}</strong>
        <span className={common.hint}>
          {[
            you ? trans("proposals.you") : null,
            at ? stamp(at) : trans("collaborations.agreement.notYet"),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </span>
      <Badge className={at ? common.badgeSuccess : common.badgeWarning}>
        {at ? <Check data-icon="inline-start" /> : <Clock data-icon="inline-start" />}
        {at
          ? trans("collaborations.agreement.approved")
          : trans("collaborations.agreement.pending")}
      </Badge>
    </div>
  );
}

// C07 · The workspace: deliverables and their stage, the terms, what to do if something slips.
function Workspace({
  c,
  other,
  busy,
  onAdvance,
  onPaid,
  onCancel,
  onShowAgreement,
  onSeed,
  thread,
}: {
  c: CollaborationDetail;
  other: string;
  busy: boolean;
  onAdvance: () => void;
  onPaid: () => void;
  onCancel: () => void;
  onShowAgreement: () => void;
  onSeed: (text: string) => void;
  /** The thread card, shown under the deliverables as on the mockup. */
  thread: React.ReactNode;
}) {
  const isBrand = c.my_side === "BRAND";
  const perms = c.permissions;
  const ctx = c.context;
  const done = PROGRESS[c.status];
  const pct = Math.round((done / STAGES.length) * 100);
  const left = daysLeft(c.ends_on);
  const exclusiveUntil =
    ctx?.exclusivity_days && c.ends_on
      ? new Date(Date.parse(c.ends_on) + ctx.exclusivity_days * 86_400_000).toISOString()
      : null;

  return (
    <>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("collaborations.title"), to: paths.dashboard.collaborations },
              { label: c.campaign.title },
            ]}
          />
          <h1 className={styles.titleLine}>
            {c.campaign.title} · {other}
            <Badge className={statusBadgeClass(c.status)}>
              {trans(`collaborations.columns.${c.status}` as never)}
            </Badge>
          </h1>
          <p className={common.pageDescription}>
            {[
              c.agreed_amount !== null ? formatCurrency(c.agreed_amount, c.currency) : null,
              c.starts_on || c.ends_on
                ? `${shortDate(c.starts_on)} – ${shortDate(c.ends_on)}`
                : null,
              c.agreement
                ? trans("collaborations.workspace.agreementActive", {
                    n: c.agreement.version,
                    date: shortDate(
                      c.agreement.brand_approved_at && c.agreement.creator_approved_at
                        ? [c.agreement.brand_approved_at, c.agreement.creator_approved_at].sort()[1]
                        : null,
                    ),
                  })
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className={common.rowWrap}>
          <Link
            to={paths.dashboard.proposalDetail(c.proposal_id)}
            className={buttonVariants({ variant: "ghost" })}
          >
            <GitBranch data-icon="inline-start" />
            {trans("collaborations.workspace.proposal")}
          </Link>
          <Button type="button" variant="outline" onClick={onShowAgreement}>
            <FileText data-icon="inline-start" />
            {trans("collaborations.workspace.viewAgreement")}
          </Button>
        </div>
      </header>

      <div className={styles.columns}>
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("collaborations.workspace.deliverables")}
              </CardTitle>
              <div className={styles.progressLine}>
                <span className={common.hint}>
                  {trans("collaborations.workspace.stageOf", {
                    done,
                    total: STAGES.length,
                  })}
                </span>
                <Progress value={pct} className={styles.progress} />
                <span className={mergeClassProp(common.numeric, common.hint)}>{pct}%</span>
              </div>
            </CardHeader>
            <CardContent className={styles.deliverables}>
              {c.deliverables.length ? (
                c.deliverables.map((d, i) => {
                  const platform = platformOf(d.platform);
                  return (
                    <div key={`${d.content_type}-${i}`} className={styles.deliverable}>
                      <span className={styles.platformMark}>
                        {platform ? (
                          <PlatformIcon platform={platform} />
                        ) : (
                          <FileText className={common.iconMuted} aria-hidden />
                        )}
                      </span>
                      <div className={common.stackSmall}>
                        <span className={common.row}>
                          <strong>
                            {deliverableLabel(d.content_type)}
                            {d.quantity > 1 ? ` × ${d.quantity}` : ""}
                          </strong>
                          <Badge
                            variant={done === 0 ? "outline" : undefined}
                            className={
                              done >= 3
                                ? common.badgeSuccess
                                : done > 0
                                  ? common.badgeWarning
                                  : undefined
                            }
                          >
                            {trans(
                              `collaborations.workspace.itemState.${done >= 3 ? "live" : done > 0 ? "inReview" : c.status === "IN_PRODUCTION" ? "inProduction" : "notStarted"}`,
                            )}
                          </Badge>
                        </span>
                        <span className={styles.stages}>
                          {STAGES.map((s, k) => (
                            <span
                              key={s}
                              className={mergeClassProp(styles.stage, k < done && styles.stageDone)}
                            >
                              {k < done ? (
                                <Check className={common.iconSmall} aria-hidden />
                              ) : (
                                <CircleDot className={common.iconSmall} aria-hidden />
                              )}
                              {trans(`collaborations.workspace.stages.${s}`)}
                            </span>
                          ))}
                        </span>
                        {done < 3 && c.ends_on ? (
                          <span
                            className={mergeClassProp(
                              common.hint,
                              common.row,
                              left !== null && left < 0 && styles.overdue,
                            )}
                          >
                            <CalendarDays className={common.iconSmall} aria-hidden />
                            {left !== null && left < 0
                              ? trans("collaborations.workspace.overdue", {
                                  date: shortDate(c.ends_on),
                                })
                              : trans("collaborations.workspace.dueBy", {
                                  date: shortDate(c.ends_on),
                                  n: left ?? 0,
                                })}
                          </span>
                        ) : null}
                      </div>
                    </div>
                  );
                })
              ) : (
                <p className={common.hint}>{trans("collaborations.workspace.noDeliverables")}</p>
              )}
              {perms.next_status ? (
                <div className={styles.nextAction}>
                  <span className={common.hint}>
                    {trans(`collaborations.workspace.nextHint.${perms.next_status}` as never)}
                  </span>
                  <span className={common.rowWrap}>
                    {isBrand && c.status === "IN_REVIEW" ? (
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => onSeed(trans("collaborations.workspace.changesSeed"))}
                      >
                        <Pencil data-icon="inline-start" />
                        {trans("collaborations.workspace.requestChanges")}
                      </Button>
                    ) : null}
                    <Button type="button" onClick={onAdvance} disabled={busy}>
                      {busy ? (
                        <Spinner data-icon="inline-start" />
                      ) : perms.next_status === "COMPLETED" ? (
                        <Check data-icon="inline-start" />
                      ) : (
                        <ArrowRight data-icon="inline-start" />
                      )}
                      {trans(`collaborations.workspace.next.${perms.next_status}` as never)}
                    </Button>
                  </span>
                </div>
              ) : c.status !== "CANCELLED" ? (
                <p className={mergeClassProp(common.hint, styles.nextAction)}>
                  {trans(
                    `collaborations.workspace.waiting.${isBrand ? "BRAND" : "CREATOR"}.${c.status}` as never,
                    { name: other },
                  )}
                </p>
              ) : null}
            </CardContent>
          </Card>
          {thread}
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader className={styles.cardHeadRow}>
              <CardTitle className={common.cardTitle}>
                {trans("collaborations.workspace.terms")}
              </CardTitle>
              <Button type="button" variant="ghost" size="sm" onClick={onShowAgreement}>
                {trans("collaborations.workspace.agreementLink")}
                <ArrowRight data-icon="inline-end" />
              </Button>
            </CardHeader>
            <CardContent>
              <dl className={styles.facts}>
                <Fact
                  label={trans("collaborations.workspace.fee")}
                  value={[
                    c.agreed_amount !== null ? formatCurrency(c.agreed_amount, c.currency) : "—",
                    ctx?.payment_terms_days
                      ? trans("collaborations.workspace.payWithin", {
                          days: ctx.payment_terms_days,
                        })
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                />
                {ctx?.constraints.length ? (
                  <Fact
                    label={trans("collaborations.workspace.claims")}
                    value={ctx.constraints.join("; ")}
                  />
                ) : null}
                {ctx?.exclusivity_days ? (
                  <Fact
                    label={trans("collaborations.workspace.exclusive")}
                    value={trans("collaborations.workspace.exclusiveValue", {
                      scope: ctx.exclusivity_scope || trans("proposals.detail.competitors"),
                      date: exclusiveUntil
                        ? shortDate(exclusiveUntil)
                        : `${ctx.exclusivity_days} d`,
                    })}
                  />
                ) : null}
                <Fact
                  label={trans("collaborations.workspace.payment")}
                  value={
                    c.paid_at
                      ? trans("collaborations.workspace.paidOn", { date: shortDate(c.paid_at) })
                      : trans("collaborations.workspace.notPaid")
                  }
                />
              </dl>
              {perms.can_mark_paid && c.status !== "CANCELLED" ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className={styles.payAction}
                  onClick={onPaid}
                  disabled={busy}
                >
                  <Wallet data-icon="inline-start" />
                  {trans("collaborations.workspace.markPaid")}
                </Button>
              ) : null}
            </CardContent>
          </Card>

          {!isBrand && ctx?.exclusivity_days && c.status !== "CANCELLED" ? (
            <Alert className={styles.flagAlert}>
              <AlertTriangle />
              <AlertTitle>{trans("collaborations.workspace.affectsTitle")}</AlertTitle>
              <AlertDescription>
                {trans("collaborations.workspace.affectsBody", {
                  scope: ctx.exclusivity_scope || trans("proposals.detail.competitors"),
                  date: exclusiveUntil ? shortDate(exclusiveUntil) : "",
                })}
              </AlertDescription>
            </Alert>
          ) : null}

          {c.status !== "COMPLETED" && c.status !== "CANCELLED" ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("collaborations.workspace.wrongTitle")}
                </CardTitle>
                <CardDescription>
                  {trans("collaborations.workspace.wrongBody", { name: other })}
                </CardDescription>
              </CardHeader>
              <CardContent className={styles.moves}>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => onSeed(trans("collaborations.workspace.deadlineSeed"))}
                >
                  <CalendarDays data-icon="inline-start" />
                  {trans("collaborations.workspace.changeDeadline")}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  className={styles.dangerAction}
                  onClick={() => onSeed(trans("collaborations.workspace.issueSeed"))}
                >
                  <Flag data-icon="inline-start" />
                  {trans("collaborations.workspace.raiseIssue")}
                </Button>
                {perms.can_cancel ? (
                  <Button
                    type="button"
                    variant="ghost"
                    className={styles.dangerAction}
                    onClick={onCancel}
                  >
                    <XCircle data-icon="inline-start" />
                    {trans("collaborations.workspace.cancel")}
                  </Button>
                ) : null}
              </CardContent>
            </Card>
          ) : null}
        </aside>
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

export { CollaborationDetailPage as Component };
