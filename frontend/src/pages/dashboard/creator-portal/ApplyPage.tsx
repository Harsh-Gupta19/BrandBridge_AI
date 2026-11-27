import {
  AlertTriangle,
  CheckCircle2,
  CircleHelp,
  ExternalLink,
  Info,
  ListChecks,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  WandSparkles,
  X,
  XCircle,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { isAiChainsEnabled } from "@/features/ai/flags";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { aiService } from "@/services/Ai/aiService";
import { Deliverable } from "@/services/Campaigns/types";
import { Platform } from "@/services/Creators/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ApplyCheck, ApplyContext } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { initials, percent } from "../campaigns/discovery/format";
import { deliverableLabel } from "../proposals/deliverables";
import styles from "./ApplyPage.module.scss";

const MAX_MESSAGE = 1500;

interface Line {
  content_type: string;
  platform: string | null;
  quantity: number;
  unit: string;
}

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

function platformOf(value: string | null): Platform | null {
  return value && (Object.values(Platform) as string[]).includes(value)
    ? (value as Platform)
    : null;
}

// C01 · Apply to a campaign: what to deliver comes from the brand's ask, prices from my own
// card, the message is mine (a plain suggestion to start from), and the checks before sending
// say whether it fits my floor, my dates, my monthly slots and the brief's exclusivity.
export function ApplyPage() {
  const { id = "" } = useParams();
  // A different campaign is a different proposal: start from its own ask and suggestion.
  return <ApplyView key={id} id={id} />;
}

function ApplyView({ id }: { id: string }) {
  const { navigateTo } = useAppNavigate();
  const aiOn = isAiChainsEnabled();
  const [lines, setLines] = useState<Line[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  // Where the message came from (the badge) and the AI draft's run, sent with the proposal so
  // the server can mark it AI-assisted (LangChain proposal_draft_v1, creator side).
  const [source, setSource] = useState<"ai" | "template" | "saved">("template");
  const [runId, setRunId] = useState<string | null>(null);
  const draft = useApi((signal, creatorId: string) =>
    aiService.proposalDraft(signal, id, creatorId), {
    onSuccess: (data) => {
      // A template answer (AI failed or a number did not check out) keeps the message.
      if (data.source !== "ai") return;
      setMessage(data.message.slice(0, MAX_MESSAGE));
      setSource("ai");
      setRunId(data.run_id);
    },
  });
  const ctx = useApi((signal) => proposalService.applyContext(signal, id), {
    immediate: true,
    onSuccess: (data: ApplyContext) => {
      setLines(
        data.lines.map((l) => ({
          content_type: l.content_type,
          platform: l.platform,
          quantity: l.quantity,
          unit: l.unit_rate !== null ? String(l.unit_rate) : "",
        })),
      );
      setMessage(data.draft);
      setSource(data.saved_draft ? "saved" : "template");
      if (aiOn && !data.saved_draft && !data.open_proposal_id) void draft.execute(data.creator_id);
    },
  });
  const asking = useMemo(
    () => (lines ?? []).reduce((sum, l) => sum + (Number(l.unit) || 0) * l.quantity, 0),
    [lines],
  );
  const send = useApi(
    (signal, status: "SUBMITTED" | "DRAFT") =>
      proposalService.pitch(signal, id, {
        message: (message ?? "").trim() || null,
        amount: asking || null,
        deliverables: (lines ?? []).map((l) => ({
          content_type: l.content_type,
          quantity: l.quantity,
          platform: l.platform,
        })),
        match_score_id: ctx.data?.match_score_id ?? null,
        status,
        ai_draft_run_id: source === "ai" ? runId : null,
      }),
    // C01 "Send proposal → C03": back to the list, where the new row reads "Waiting on them".
    // "Save draft keeps status DRAFT": the page stays, the draft comes back next time.
    {
      onSuccess: (data) => {
        if (data.status === "DRAFT") setSource("saved");
        else navigateTo(paths.dashboard.proposals);
      },
    },
  );

  if (ctx.error) return <ErrorScreen error={ctx.error} onRetry={() => void ctx.execute()} />;
  if (!ctx.data || lines === null || message === null) return <PageLoader />;
  const c = ctx.data;
  const belowFloor = c.floor !== null && asking > 0 && asking < c.floor;
  const overCap = c.cap !== null && asking > c.cap;
  const missing = Object.values(Deliverable).filter(
    (d) => !lines.some((l) => l.content_type === d),
  );
  const update = (i: number, patch: Partial<Line>) =>
    setLines(lines.map((l, k) => (k === i ? { ...l, ...patch } : l)));

  // The floor check follows what the creator is asking now, not the card total.
  const checks: ApplyCheck[] = c.checks.map((check) =>
    check.key === "floor" && c.floor !== null && asking > 0
      ? { ...check, status: belowFloor ? "BLOCK" : "OK" }
      : check,
  );

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("apply.crumbOpportunities"), to: paths.dashboard.opportunities },
              { label: c.title, to: paths.dashboard.opportunityDetail(c.campaign_id, c.creator_id) },
              { label: trans("apply.crumb") },
            ]}
          />
          <h1 className={styles.titleLine}>
            {trans("apply.title", { brand: c.brand_name })}
            <Badge variant="outline">{trans("apply.draft")}</Badge>
          </h1>
          <p className={common.pageDescription}>
            {trans("apply.subtitle", { campaign: c.title, brand: c.brand_name })}
          </p>
        </div>
        <Link
          to={paths.dashboard.opportunityDetail(c.campaign_id, c.creator_id)}
          className={buttonVariants({ variant: "outline" })}
        >
          <ExternalLink data-icon="inline-start" />
          {trans("apply.viewCampaign")}
        </Link>
      </header>

      {c.open_proposal_id ? (
        <Alert>
          <Info />
          <AlertDescription>
            {trans("apply.alreadyOpen")}{" "}
            <Link to={paths.dashboard.proposalDetail(c.open_proposal_id)} className={common.link}>
              {trans("apply.openIt")}
            </Link>
          </AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.columns}>
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader className={styles.cardHeadRow}>
              <div className={common.stackSmall}>
                <CardTitle className={common.cardTitle}>{trans("apply.deliverTitle")}</CardTitle>
                <CardDescription>
                  {trans("apply.deliverBody", { brand: c.brand_name })}
                </CardDescription>
              </div>
              <Badge className={common.badgeSuccess}>
                <CheckCircle2 data-icon="inline-start" />
                {trans("apply.fromCard")}
              </Badge>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <div className={styles.lines} role="table">
                <div className={mergeClassProp(styles.line, styles.lineHead)} role="row">
                  <span role="columnheader">{trans("apply.columns.deliverable")}</span>
                  <span role="columnheader">{trans("apply.columns.qty")}</span>
                  <span role="columnheader" className={styles.right}>
                    {trans("apply.columns.unit")}
                  </span>
                  <span role="columnheader" className={styles.right}>
                    {trans("apply.columns.total")}
                  </span>
                  <span role="columnheader" />
                </div>
                {lines.map((l, i) => {
                  const platform = platformOf(l.platform);
                  return (
                    <div key={`${l.content_type}-${i}`} className={styles.line} role="row">
                      <span role="cell" className={common.row}>
                        {platform ? <PlatformIcon platform={platform} /> : null}
                        <span className={common.textColumn}>
                          <strong>{deliverableLabel(l.content_type)}</strong>
                          <span className={common.hint}>
                            {c.lines.some((x) => x.content_type === l.content_type)
                              ? trans("apply.theirAsk")
                              : trans("apply.youAdded")}
                          </span>
                        </span>
                      </span>
                      <span role="cell">
                        <Input
                          type="number"
                          min={1}
                          max={20}
                          value={l.quantity}
                          aria-label={trans("apply.columns.qty")}
                          className={styles.qty}
                          onChange={(e) =>
                            update(i, { quantity: Math.max(1, Number(e.target.value) || 1) })
                          }
                        />
                      </span>
                      <span role="cell" className={styles.right}>
                        <Input
                          type="number"
                          min={0}
                          step={100}
                          value={l.unit}
                          placeholder={trans("apply.notOnCard")}
                          aria-label={trans("apply.columns.unit")}
                          className={styles.unit}
                          onChange={(e) => update(i, { unit: e.target.value })}
                        />
                      </span>
                      <span
                        role="cell"
                        className={mergeClassProp(styles.right, common.numeric, styles.lineTotal)}
                      >
                        {l.unit ? formatCurrency((Number(l.unit) || 0) * l.quantity) : "—"}
                      </span>
                      <span role="cell" className={styles.right}>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          aria-label={trans("apply.remove", {
                            name: deliverableLabel(l.content_type),
                          })}
                          onClick={() => setLines(lines.filter((_, k) => k !== i))}
                        >
                          <X />
                        </Button>
                      </span>
                    </div>
                  );
                })}
              </div>
              <div className={styles.totalRow}>
                {missing.length ? (
                  <Select
                    value=""
                    onValueChange={(value) =>
                      setLines([
                        ...lines,
                        {
                          content_type: value,
                          platform: value.split("_")[0] ?? null,
                          quantity: 1,
                          unit: "",
                        },
                      ])
                    }
                  >
                    <SelectTrigger className={styles.addSelect} aria-label={trans("apply.add")}>
                      <Plus data-icon="inline-start" />
                      <SelectValue placeholder={trans("apply.add")} />
                    </SelectTrigger>
                    <SelectContent>
                      {missing.map((d) => (
                        <SelectItem key={d} value={d}>
                          {deliverableLabel(d)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <span />
                )}
                <span className={common.row}>
                  <span className={common.hint}>{trans("apply.asking")}</span>
                  <span className={styles.bigAmount}>{formatCurrency(asking)}</span>
                </span>
              </div>
              <p className={mergeClassProp(common.hint, common.row, overCap && styles.warnText)}>
                {overCap ? (
                  <AlertTriangle className={common.iconSmall} aria-hidden />
                ) : (
                  <Info className={common.iconSmall} aria-hidden />
                )}
                {c.cap === null
                  ? trans("apply.noCap")
                  : overCap
                    ? trans("apply.overCap", { cap: formatCurrency(c.cap) })
                    : asking === c.cap
                      ? trans("apply.atCap", { cap: formatCurrency(c.cap) })
                      : trans("apply.underCap", { cap: formatCurrency(c.cap) })}
              </p>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader className={styles.cardHeadRow}>
              <div className={common.stackSmall}>
                <CardTitle className={common.cardTitle}>{trans("apply.messageTitle")}</CardTitle>
                <CardDescription>{trans("apply.messageBody")}</CardDescription>
              </div>
              <span className={common.rowWrap}>
                <Badge variant={source === "ai" ? "outline" : "secondary"}>
                  {draft.isLoading ? <Spinner aria-hidden /> : source === "ai" ? <WandSparkles aria-hidden /> : null}
                  {draft.isLoading
                    ? trans("apply.drafting")
                    : source === "ai"
                      ? trans("apply.aiDraft")
                      : source === "saved"
                        ? trans("apply.savedDraft")
                        : trans("apply.suggested")}
                </Badge>
                {aiOn ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void draft.execute(c.creator_id)}
                    disabled={draft.isLoading || Boolean(c.open_proposal_id)}
                  >
                    <RefreshCw data-icon="inline-start" />
                    {trans("apply.redraft")}
                  </Button>
                ) : (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setMessage(c.draft)}
                    disabled={message === c.draft}
                  >
                    <RotateCcw data-icon="inline-start" />
                    {trans("apply.reset")}
                  </Button>
                )}
              </span>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <Textarea
                value={message}
                onChange={(e) => setMessage(e.target.value.slice(0, MAX_MESSAGE))}
                rows={6}
                aria-label={trans("apply.messageTitle")}
              />
              <span className={mergeClassProp(common.hint, styles.right)}>
                {message.length} / {MAX_MESSAGE}
              </span>
              <p className={common.hint}>
                {source === "ai"
                  ? trans("apply.aiNote", { brand: c.brand_name })
                  : trans("apply.messageNote", { brand: c.brand_name })}
              </p>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("apply.sendingTitle")}</CardTitle>
            </CardHeader>
            <CardContent>
              <ol className={styles.steps}>
                {(["sent", "version", c.reciprocal !== null ? "linked" : "unlinked"] as const).map(
                  (k, i) => (
                    <li key={k} className={styles.step}>
                      <span className={styles.stepNumber}>{i + 1}</span>
                      <span className={common.textColumn}>
                        <strong>
                          {trans(`apply.sending.${k}.title`, {
                            brand: c.brand_name,
                            amount: formatCurrency(asking),
                            match: percent(c.reciprocal),
                          })}
                        </strong>
                        <span className={common.hint}>{trans(`apply.sending.${k}.body`)}</span>
                      </span>
                    </li>
                  ),
                )}
              </ol>
            </CardContent>
          </Card>

          {send.error ? (
            <Alert variant="destructive">
              <AlertDescription>{send.error.message}</AlertDescription>
            </Alert>
          ) : null}
          <div className={styles.actionBar}>
            <Link
              to={paths.dashboard.opportunityDetail(c.campaign_id, c.creator_id)}
              className={buttonVariants({ variant: "ghost" })}
            >
              {trans("apply.cancel")}
            </Link>
            <span className={common.rowWrap}>
              <span className={common.hint}>
                {draft.isLoading
                  ? trans("apply.waitingForDraft")
                  : belowFloor
                    ? trans("apply.blockedFloor")
                    : source === "saved" && send.data?.status === "DRAFT"
                      ? trans("apply.savedNote")
                      : trans("apply.withdrawNote", { brand: c.brand_name })}
              </span>
              <Button
                type="button"
                variant="outline"
                onClick={() => void send.execute("DRAFT")}
                disabled={send.isLoading || draft.isLoading || Boolean(c.open_proposal_id)}
              >
                {trans("apply.saveDraft")}
              </Button>
              <Button
                type="button"
                onClick={() => void send.execute("SUBMITTED")}
                disabled={
                  send.isLoading ||
                  draft.isLoading ||
                  belowFloor ||
                  !lines.length ||
                  Boolean(c.open_proposal_id)
                }
              >
                {send.isLoading ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <Send data-icon="inline-start" />
                )}
                {trans("apply.send")}
              </Button>
            </span>
          </div>
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ListChecks className={common.iconMuted} aria-hidden />
                {trans("apply.beforeTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.checks}>
              {checks.map((check) => (
                <CheckRow key={check.key} check={check} c={c} asking={asking} />
              ))}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("apply.campaignTitle")}</CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <div className={styles.brand}>
                <span className={styles.avatar} aria-hidden>
                  {initials(c.brand_name)}
                </span>
                <span className={common.textColumn}>
                  <strong>{c.brand_name}</strong>
                  <span className={common.hint}>
                    {[c.brand_industry, c.brand_city].filter(Boolean).join(" · ")}
                  </span>
                </span>
                {c.reciprocal !== null ? (
                  <Badge className={styles.matchBadge}>{percent(c.reciprocal)}</Badge>
                ) : null}
              </div>
              <dl className={styles.facts}>
                <Fact label={trans("apply.facts.campaign")} value={c.title} />
                {c.starts_on || c.ends_on ? (
                  <Fact
                    label={trans("apply.facts.window")}
                    value={`${shortDate(c.starts_on)} – ${shortDate(c.ends_on)}`}
                  />
                ) : null}
                {c.cap !== null ? (
                  <Fact
                    label={trans("apply.facts.cap")}
                    value={trans("apply.perCreator", { cap: formatCurrency(c.cap) })}
                  />
                ) : null}
                <Fact
                  label={trans("apply.facts.ask")}
                  value={c.lines.map((l) => deliverableLabel(l.content_type)).join(" + ") || "—"}
                />
                {c.exclusivity_days ? (
                  <Fact
                    label={trans("apply.facts.exclusivity")}
                    value={trans("proposals.detail.exclusivityValue", {
                      days: c.exclusivity_days,
                      scope: c.exclusivity_scope || trans("proposals.detail.competitors"),
                    })}
                  />
                ) : null}
                {c.constraints.length ? (
                  <Fact label={trans("apply.facts.claims")} value={c.constraints.join("; ")} />
                ) : null}
              </dl>
            </CardContent>
          </Card>
        </aside>
      </div>
    </section>
  );
}

// One "Before you send" line: an icon for its status, a title and a plain explanation.
function CheckRow({ check, c, asking }: { check: ApplyCheck; c: ApplyContext; asking: number }) {
  const Icon =
    check.status === "OK"
      ? CheckCircle2
      : check.status === "BLOCK"
        ? XCircle
        : check.status === "WARN"
          ? AlertTriangle
          : CircleHelp;
  const values = {
    floor: c.floor !== null ? formatCurrency(c.floor) : "",
    asking: formatCurrency(asking),
    brand: c.brand_name,
    from: shortDate(c.starts_on),
    to: shortDate(c.ends_on),
    used: c.slots_used,
    total: c.slots_total ?? 0,
    days: c.exclusivity_days ?? 0,
    scope: c.exclusivity_scope || trans("proposals.detail.competitors"),
  };
  return (
    <div className={styles.check}>
      <Icon
        className={mergeClassProp(
          common.iconSmall,
          check.status === "OK" && styles.ok,
          check.status === "WARN" && styles.warn,
          check.status === "BLOCK" && styles.block,
          check.status === "UNKNOWN" && common.iconMuted,
        )}
        aria-hidden
      />
      <span className={common.textColumn}>
        <strong>{trans(`apply.checks.${check.key}.${check.status}.title` as never, values)}</strong>
        <span className={common.hint}>
          {trans(`apply.checks.${check.key}.${check.status}.body` as never, values)}
        </span>
      </span>
    </div>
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

export { ApplyPage as Component };
