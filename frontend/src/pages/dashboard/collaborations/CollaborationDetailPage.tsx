import {
  AlertTriangle,
  BookOpen,
  Check,
  CircleDot,
  Clock,
  FileText,
  GitBranch,
  Pencil,
  Printer,
  Sparkles,
} from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import type {
  Agreement,
  ClauseSource,
  CollaborationDetail,
} from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { plural } from "@/utils/plural";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { initials } from "../campaigns/discovery/format";
import { ThreadCard } from "../proposals/ThreadCard";
import styles from "./CollaborationDetailPage.module.scss";

type Action = "draft" | "approve" | "message";

const THREAD_INPUT = "collaboration-reply";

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

// C06 · Agreement: every clause with where it came from, both approvals, and the thread to
// question a clause. The C07 workspace and C08 (once delivered) come with Flow 08.
export function CollaborationDetailPage() {
  const { id = "" } = useParams();
  // Keyed by the id: opening another collaboration from here loads it, not the one before.
  return <CollaborationDetail key={id} id={id} />;
}

function CollaborationDetail({ id }: { id: string }) {
  const [data, setData] = useState<CollaborationDetail>();
  const [seed, setSeed] = useState({ text: "", n: 0 });
  const load = useApi((signal) => proposalService.collaboration(signal, id), {
    immediate: true,
    onSuccess: setData,
  });
  const act = useApi(
    (signal, action: Action, body?: string) => {
      switch (action) {
        case "draft":
          return proposalService.draftAgreement(signal, id);
        case "approve":
          return proposalService.approveAgreement(signal, id);
        default:
          return proposalService.collaborationMessage(signal, id, body ?? "");
      }
    },
    {
      onSuccess: setData,
    },
  );

  if (load.error) return <ErrorScreen error={load.error} onRetry={() => void load.execute()} />;
  if (!data) return <PageLoader />;
  const c = data;
  const isBrand = c.my_side === "BRAND";
  const other = isBrand ? c.creator.name : c.brand.name;
  const agreement = c.agreement;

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

  return (
    <section className={styles.root}>
      <AgreementView
        c={c}
        agreement={agreement}
        other={other}
        busy={act.isLoading}
        onApprove={() => void act.execute("approve")}
        onDraft={() => void act.execute("draft")}
        onRequestChange={() => seedThread(trans("collaborations.agreement.changeSeed"))}
      />
      {failed}
      <div className={styles.threadRow}>{thread}</div>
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
              { label: trans("nav.proposals"), to: paths.dashboard.proposals },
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

export { CollaborationDetailPage as Component };
