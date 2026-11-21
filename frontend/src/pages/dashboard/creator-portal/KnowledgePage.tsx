import {
  BookOpen,
  Building2,
  Copy,
  FileText,
  ListOrdered,
  Lock,
  SearchX,
  Send,
  ShieldCheck,
  SquareArrowOutUpRight,
} from "lucide-react";
import { type FormEvent, type ReactNode, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { BrandView, KnowledgeAnswer } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { initials } from "../campaigns/discovery/format";
import styles from "./KnowledgePage.module.scss";

const SUGGESTIONS = ["disclosure", "revisions", "other"] as const;
const MIN_QUESTION = 3;

interface Turn {
  id: number;
  question: string;
  askedAt: Date;
  answer?: KnowledgeAnswer;
  failed?: string;
}

// B15 · Creator knowledge: ask one brand's uploaded documents. Every answer comes from the
// knowledge service as it is: cited pages, the closest passages, or an honest "I don't know"
// with a drafted question to ask the brand instead. The id is a campaign id; switching brand
// changes it, so the page is keyed by it and loads afresh.
export function KnowledgePage() {
  const { id = "" } = useParams();
  return <KnowledgeView key={id} id={id} />;
}

function KnowledgeView({ id }: { id: string }) {
  const { navigateTo } = useAppNavigate();
  const brand = useApi((signal) => recommendationService.brandView(signal, id), {
    immediate: true,
  });
  const feed = useApi((signal) => recommendationService.opportunities(signal, 75), {
    immediate: true,
  });
  const me = useApi(creatorService.getMine, { immediate: true });

  // Brands from my feed, each with one campaign to ask through.
  const brands = useMemo(() => {
    const seen = new Map<string, string>();
    for (const item of feed.data?.items ?? [])
      if (!seen.has(item.campaign.brand_name)) seen.set(item.campaign.brand_name, item.campaign.id);
    return [...seen.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [feed.data]);

  if (brand.error) return <ErrorScreen error={brand.error} onRetry={() => void brand.execute()} />;
  if (!brand.data) return <PageLoader />;
  const b = brand.data;
  const current = brands.some(([name]) => name === b.brand_name) ? b.brand_name : undefined;

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[{ label: trans("knowledgePage.crumbKnowledge") }, { label: b.brand_name }]}
      />

      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>
            {trans("knowledgePage.title", { brand: b.brand_name })}
          </h1>
          <p className={common.pageDescription}>{trans("knowledgePage.description")}</p>
        </div>
        <div className={common.rowWrap}>
          <Link
            to={paths.dashboard.brandView(id)}
            className={buttonVariants({ variant: "ghost", size: "sm" })}
          >
            {trans("knowledgePage.brandPage")}
          </Link>
          {brands.length > 1 ? (
            <Select
              value={current}
              onValueChange={(name) => {
                const campaignId = brands.find(([n]) => n === name)?.[1];
                if (campaignId) navigateTo(paths.dashboard.opportunityKnowledge(campaignId));
              }}
            >
              <SelectTrigger
                className={styles.switch}
                aria-label={trans("knowledgePage.switchBrand")}
              >
                <Building2 className={common.iconMuted} aria-hidden />
                <SelectValue placeholder={trans("knowledgePage.switchBrand")} />
              </SelectTrigger>
              <SelectContent>
                {brands.map(([name]) => (
                  <SelectItem key={name} value={name}>
                    {name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : null}
        </div>
      </header>

      <div className={styles.columns}>
        <Conversation
          brand={b}
          campaignId={id}
          me={initials(me.data?.display_name ?? trans("knowledgePage.you"))}
        />
        <aside className={styles.side}>
          <SearchableCard brand={b} />
          <div className={styles.honest}>
            <ShieldCheck className={common.iconMuted} aria-hidden />
            <div className={common.stackTight}>
              <p className={styles.honestTitle}>{trans("knowledgePage.honestTitle")}</p>
              <p className={common.hint}>{trans("knowledgePage.honestBody")}</p>
            </div>
          </div>
          <HowCard brand={b} />
        </aside>
      </div>
    </section>
  );
}

function Conversation({
  brand,
  campaignId,
  me,
}: {
  brand: BrandView;
  campaignId: string;
  me: string;
}) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const ask = useApi((signal, q: string) =>
    recommendationService.askKnowledge(signal, {
      owner_id: brand.brand_id,
      question: q,
      campaign_id: brand.ask_campaign_id ?? campaignId,
    }),
  );
  const canAsk = brand.ask_campaign_id !== null && brand.documents.length > 0;

  const send = async (text: string) => {
    const q = text.trim();
    if (!canAsk || ask.isLoading || q.length < MIN_QUESTION) return;
    const turnId = Date.now();
    setTurns((all) => [...all, { id: turnId, question: q, askedAt: new Date() }]);
    setQuestion("");
    const answer = await ask.execute(q);
    setTurns((all) =>
      all.map((t) =>
        t.id === turnId
          ? { ...t, answer, failed: answer ? undefined : trans("knowledgePage.failed") }
          : t,
      ),
    );
  };

  if (!brand.documents.length)
    return (
      <Card className={common.cardRoomy}>
        <CardContent>
          <Empty>
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <BookOpen />
              </EmptyMedia>
              <EmptyTitle>{trans("knowledgePage.noDocsTitle")}</EmptyTitle>
              <EmptyDescription>
                {trans("knowledgePage.noDocs", { brand: brand.brand_name })}
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        </CardContent>
      </Card>
    );

  return (
    <Card className={styles.chat}>
      <CardContent className={styles.thread}>
        {!canAsk ? (
          <p className={styles.locked}>
            <Lock className={common.iconSmall} aria-hidden />
            {trans("knowledgePage.locked", { brand: brand.brand_name })}
          </p>
        ) : turns.length === 0 ? (
          <p className={common.hint}>{trans("knowledgePage.empty")}</p>
        ) : null}
        {turns.map((turn) => (
          <div key={turn.id} className={common.stack}>
            <Message who={trans("knowledgePage.you")} at={turn.askedAt} avatar={me} mine>
              <p className={styles.question}>{turn.question}</p>
            </Message>
            <Message who={trans("knowledgePage.assistant")} at={turn.askedAt}>
              {turn.answer ? (
                <Answer answer={turn.answer} brand={brand} campaignId={campaignId} />
              ) : turn.failed !== undefined ? (
                <p className={styles.failed}>{turn.failed}</p>
              ) : (
                <div className={styles.answer} aria-label={trans("knowledgePage.thinking")}>
                  <Skeleton className={styles.skeletonLine} />
                  <Skeleton className={styles.skeletonLine} />
                  <Skeleton className={styles.skeletonShort} />
                </div>
              )}
            </Message>
          </div>
        ))}
      </CardContent>

      <div className={styles.composer}>
        <div className={styles.suggestions}>
          {SUGGESTIONS.map((key) => (
            <button
              key={key}
              type="button"
              className={styles.suggestion}
              disabled={!canAsk || ask.isLoading}
              onClick={() => void send(trans(`knowledgePage.suggestions.${key}`))}
            >
              {trans(`knowledgePage.suggestions.${key}`)}
            </button>
          ))}
        </div>
        <form
          className={styles.form}
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            void send(question);
          }}
        >
          <Input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder={trans("knowledgePage.placeholder")}
            aria-label={trans("knowledgePage.placeholder")}
            maxLength={500}
            disabled={!canAsk}
          />
          <Button
            type="submit"
            disabled={!canAsk || ask.isLoading || question.trim().length < MIN_QUESTION}
          >
            {ask.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Send data-icon="inline-start" />
            )}
            {trans("knowledgePage.ask")}
          </Button>
        </form>
      </div>
    </Card>
  );
}

// One message: avatar, who and when, then the bubble.
function Message({
  who,
  at,
  avatar,
  mine,
  children,
}: {
  who: string;
  at: Date;
  avatar?: string;
  mine?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={styles.message}>
      {mine ? (
        <span className={styles.avatarMine} aria-hidden>
          {avatar}
        </span>
      ) : (
        <span className={styles.avatarApp} aria-hidden>
          <span className={styles.avatarDot} />
        </span>
      )}
      <div className={styles.messageBody}>
        <p className={styles.messageMeta}>
          <span className={styles.who}>{who}</span>
          <span>{at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</span>
        </p>
        {children}
      </div>
    </div>
  );
}

// The service's answer as it came: cited text, the closest passages, or a refusal with a
// drafted question for the application.
function Answer({
  answer,
  brand,
  campaignId,
}: {
  answer: KnowledgeAnswer;
  brand: BrandView;
  campaignId: string;
}) {
  const [copied, setCopied] = useState(false);
  if (answer.status === "REFUSED") {
    const draft = trans("knowledgePage.draft", { question: answer.question });
    return (
      <div className={styles.answer}>
        <Badge variant="secondary" className={styles.statusBadge}>
          <SearchX data-icon="inline-start" aria-hidden />
          {trans("knowledgePage.noMatch")}
        </Badge>
        <p className={styles.answerText}>
          {trans("knowledgePage.refused", { brand: brand.brand_name })}
        </p>
        <div className={styles.draft}>
          <p className={common.eyebrow}>{trans("knowledgePage.draftTitle")}</p>
          <p className={styles.draftText}>“{draft}”</p>
          <div className={common.rowWrap}>
            <Link
              to={paths.dashboard.opportunityApply(campaignId)}
              state={{ draftQuestion: draft }}
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              <SquareArrowOutUpRight data-icon="inline-start" />
              {trans("knowledgePage.addToApplication")}
            </Link>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() =>
                void navigator.clipboard
                  .writeText(draft)
                  .then(() => setCopied(true))
                  .catch(() => setCopied(false))
              }
            >
              <Copy data-icon="inline-start" />
              {trans(copied ? "knowledgePage.copied" : "knowledgePage.copy")}
            </Button>
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className={styles.answer}>
      {answer.status === "FALLBACK" ? (
        <Badge variant="secondary" className={styles.statusBadge}>
          {trans("knowledgePage.closest")}
        </Badge>
      ) : null}
      <p className={styles.answerText}>{answer.text}</p>
      {answer.sources.length ? (
        <ul className={styles.sources}>
          {answer.sources.map((s) => (
            <li key={s.n} className={styles.source}>
              <FileText className={common.iconSmall} aria-hidden />
              <span>
                [{s.n}] {s.filename}
                {s.page ? ` · ${trans("knowledgePage.page", { page: s.page })}` : ""}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function SearchableCard({ brand }: { brand: BrandView }) {
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <BookOpen className={common.iconMuted} aria-hidden />
          {trans("knowledgePage.searchableTitle")}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stack}>
        {brand.documents.length ? (
          <ul className={styles.docs}>
            {brand.documents.map((d) => {
              const date = new Date(d.created_at).toLocaleDateString(undefined, {
                day: "numeric",
                month: "short",
              });
              return (
                <li key={d.id} className={styles.doc}>
                  <FileText className={common.iconMuted} aria-hidden />
                  <span className={styles.docText}>
                    <span className={styles.docName}>{d.filename}</span>
                    <span className={common.hint}>
                      {d.page_count
                        ? trans("knowledgePage.docMeta", {
                            pages: d.page_count,
                            sections: d.sections,
                            date,
                          })
                        : trans("knowledgePage.docMetaNoPages", { sections: d.sections, date })}
                    </span>
                  </span>
                  <Badge
                    className={mergeClassProp(
                      d.ingest_status === "READY" && common.badgeSuccess,
                      d.ingest_status === "FAILED" && common.badgeDestructive,
                      (d.ingest_status === "PROCESSING" || d.ingest_status === "PENDING") &&
                        common.badgeWarning,
                    )}
                  >
                    {trans(`knowledgePage.status.${d.ingest_status}` as never) || d.ingest_status}
                  </Badge>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className={common.hint}>
            {trans("knowledgePage.noDocs", { brand: brand.brand_name })}
          </p>
        )}
        <div className={styles.only}>
          <span className={styles.onlyLabel}>{trans("knowledgePage.only")}</span>
          <span className={styles.onlyBody}>
            {trans("knowledgePage.onlyBody", { brand: brand.brand_name })}
          </span>
        </div>
      </CardContent>
    </Card>
  );
}

function HowCard({ brand }: { brand: BrandView }) {
  const sections = brand.documents
    .filter((d) => d.ingest_status === "READY")
    .reduce((sum, d) => sum + d.sections, 0);
  const steps = [
    trans("knowledgePage.how1", { n: sections, brand: brand.brand_name }),
    trans("knowledgePage.how2"),
    trans("knowledgePage.how3"),
  ];
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <ListOrdered className={common.iconMuted} aria-hidden />
          {trans("knowledgePage.howTitle")}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ol className={styles.steps}>
          {steps.map((step, i) => (
            <li key={step} className={styles.step}>
              <span className={styles.stepNumber}>{i + 1}</span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}

export { KnowledgePage as Component };
