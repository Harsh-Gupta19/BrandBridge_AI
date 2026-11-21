import { ArrowLeft, Check, Send, ShieldAlert, Workflow, X } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { proposalService } from "@/services/Proposals/proposalService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { WorkflowRun } from "@/services/Recommendations/types";
import common from "@/common.module.scss";

import styles from "./ApprovalPage.module.scss";
import { Breadcrumb } from "./Breadcrumb";
import { percent } from "./format";

// The human-approval step of the match workflow: the LangGraph run stops here until a person
// approves; nothing is drafted before that and nothing is sent by the system.
export function ApprovalPage() {
  const { id = "" } = useParams();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const start = useApi((signal) => recommendationService.startWorkflow(signal, id), {
    onSuccess: (run) => setSelected(new Set(run.shortlist.map((s) => String(s.creator_id)))),
  });
  const decide = useApi((signal, runId: string, approved: boolean) =>
    recommendationService.decideWorkflow(signal, runId, {
      approved,
      creator_ids: approved ? [...selected] : [],
    }),
  );
  const campaign = useApi((signal) => campaignService.get(signal, id), { immediate: true });
  const run: WorkflowRun | undefined = decide.data ?? start.data;
  const send = useApi((signal) => proposalService.inviteFromDrafts(signal, id));

  const toggle = (creatorId: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(creatorId)) next.delete(creatorId);
      else next.add(creatorId);
      return next;
    });

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[
          { label: trans("nav.campaigns"), to: paths.dashboard.campaigns },
          { label: campaign.data?.title ?? "…", to: paths.dashboard.campaignDetail(id) },
          { label: trans("discovery.list.crumb"), to: paths.dashboard.campaignRecommendations(id) },
          { label: trans("approval.crumb") },
        ]}
      />
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("approval.title")}</h1>
          <p className={common.pageDescription}>{trans("approval.description")}</p>
        </div>
        <div className={common.rowWrap}>
          <Link
            to={paths.dashboard.campaignRecommendations(id)}
            className={buttonVariants({ variant: "outline" })}
          >
            <ArrowLeft data-icon="inline-start" />
            {trans("approval.back")}
          </Link>
        {!run ? (
          <Button
            type="button"
            size="lg"
            onClick={() => void start.execute()}
            disabled={start.isLoading}
          >
            {start.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Workflow data-icon="inline-start" />
            )}
            {trans("approval.start")}
          </Button>
        ) : null}
        </div>
      </header>

      {start.error ? (
        <Alert variant="destructive">
          <AlertTitle>{trans("approval.failed")}</AlertTitle>
          <AlertDescription>{start.error.message}</AlertDescription>
        </Alert>
      ) : null}

      {run ? (
        <>
          <dl className={styles.strip}>
            <div className={styles.fact}>
              <dt className={common.eyebrow}>{trans("approval.status")}</dt>
              <dd className={styles.factValue}>
                {trans(`approval.statuses.${run.status}` as never) || run.status}
              </dd>
            </div>
            <div className={styles.fact}>
              <dt className={common.eyebrow}>{trans("approval.versions")}</dt>
              <dd className={styles.factValue}>
                {run.feature_version} · {run.model_version} · {run.state_version}
              </dd>
            </div>
            <div className={styles.fact}>
              <dt className={common.eyebrow}>{trans("approval.guidelines")}</dt>
              <dd className={styles.factValue}>{run.guidelines.length}</dd>
            </div>
          </dl>

          {run.errors.length ? (
            <Alert variant="destructive">
              <ShieldAlert aria-hidden />
              <AlertTitle>{trans("approval.blocked")}</AlertTitle>
              <AlertDescription>{run.errors.join(" ")}</AlertDescription>
            </Alert>
          ) : null}

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("approval.shortlistTitle")}</CardTitle>
              <CardDescription>{trans("approval.shortlistBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className={styles.list}>
                {run.shortlist.map((s) => {
                  const creatorId = String(s.creator_id);
                  return (
                    <li key={creatorId} className={styles.row}>
                      {run.status === "AWAITING_APPROVAL" ? (
                        <Checkbox
                          checked={selected.has(creatorId)}
                          onCheckedChange={() => toggle(creatorId)}
                          aria-label={String(s.display_name)}
                        />
                      ) : null}
                      <div className={common.textColumn}>
                        <span className={styles.name}>
                          {String(s.rank)}.{" "}
                          <Link
                            to={paths.dashboard.creatorDetailFor(creatorId, id)}
                            className={styles.nameLink}
                          >
                            {String(s.display_name)}
                          </Link>
                          <Badge variant="secondary">
                            {trans("approval.match", {
                              value: percent(
                                s.reciprocal == null ? null : Number(s.reciprocal),
                              ),
                            })}
                          </Badge>
                        </span>
                        <span className={common.hint}>{run.explanations[creatorId]}</span>
                        {run.drafts[creatorId] ? (
                          <blockquote className={styles.draft}>{run.drafts[creatorId]}</blockquote>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </CardContent>
          </Card>

          {run.status === "AWAITING_APPROVAL" ? (
            <div className={common.rowWrap}>
              <Button
                type="button"
                size="lg"
                onClick={() => void decide.execute(run.run_id, true)}
                disabled={decide.isLoading || selected.size === 0}
              >
                {decide.isLoading ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <Check data-icon="inline-start" />
                )}
                {trans("approval.approve", { count: selected.size })}
              </Button>
              <Button
                type="button"
                size="lg"
                variant="outline"
                onClick={() => void decide.execute(run.run_id, false)}
                disabled={decide.isLoading}
              >
                <X data-icon="inline-start" />
                {trans("approval.reject")}
              </Button>
            </div>
          ) : null}
          {run.status === "DRAFTED" ? (
            <div className={common.rowWrap}>
              <Button
                type="button"
                size="lg"
                onClick={() => void send.execute()}
                disabled={send.isLoading || !!send.data}
              >
                {send.isLoading ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <Send data-icon="inline-start" />
                )}
                {trans("approval.send", { count: Object.keys(run.drafts).length })}
              </Button>
              {send.data ? (
                <p className={common.hint}>
                  {trans("approval.sent", {
                    count: send.data.created.length,
                    skipped: send.data.skipped,
                  })}{" "}
                  <Link to={paths.dashboard.proposals} className={common.link}>
                    {trans("approval.openProposals")}
                  </Link>
                </p>
              ) : null}
              {send.error ? <p className={common.hint}>{send.error.message}</p> : null}
            </div>
          ) : null}
          {decide.error ? <p className={common.hint}>{decide.error.message}</p> : null}
        </>
      ) : null}
    </section>
  );
}

export { ApprovalPage as Component };
