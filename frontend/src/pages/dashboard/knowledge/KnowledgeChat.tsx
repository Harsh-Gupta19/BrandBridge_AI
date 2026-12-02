import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, CircleAlert, Quote, Send, UserRound } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z as zod } from "zod";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { FormError } from "@/components/FormError";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Field, FieldLabel } from "@/components/ui/field";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupTextarea } from "@/components/ui/input-group";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Spinner } from "@/components/ui/spinner";
import { ConversationHistory } from "@/features/knowledge/ConversationHistory";
import { answerOfMessage } from "@/features/knowledge/conversations";
import { isConversationsEnabled } from "@/features/knowledge/flags";
import { SampleBadge, SampleGuidelineNote } from "@/features/knowledge/SampleGuideline";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { knowledgeService } from "@/services/Knowledge/knowledgeService";
import type { KnowledgeAnswer, KnowledgeCitation, KnowledgeConversationHistory } from "@/services/Knowledge/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./KnowledgeChat.module.scss";

// B15 chat: the creator's questions on the right, BrandBridge's answers on the left, each with
// the pages it came from. Same API as the knowledge AskPanel (POST /knowledge/ask, scoped to the
// campaign). The thread lives in this component; with VITE_RAG_CONVERSATIONS_ENABLED the API also
// saves it (a conversation id goes with each follow-up) and past threads can be reopened.

function createSchema() {
  return zod.object({
    question: zod
      .string()
      .trim()
      .min(3, trans("knowledge.ask.tooShort"))
      .max(500, trans("knowledge.ask.tooLong")),
  });
}

type Values = zod.infer<ReturnType<typeof createSchema>>;

type Turn = { id: number; question: string; askedAt: Date; answer?: KnowledgeAnswer; failed?: boolean };

const SUGGESTIONS = ["hashtags", "claims", "otherBrands"] as const;

const timeOf = (date: Date) => date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const isHindi = (text: string) => /[ऀ-ॿ]/.test(text);

function pagesLabel({ page_from: from, page_to: to }: KnowledgeCitation): string | null {
  if (!from) return null;
  return to && to !== from
    ? trans("knowledge.answer.pages", { from, to })
    : trans("knowledge.answer.page", { page: from });
}

// "suit-sets.pdf · Specifications · p.2"; a click shows the quoted excerpt.
function Source({ citation, id }: { citation: KnowledgeCitation; id: string }) {
  const [open, setOpen] = useState(false);
  const label = [citation.title, citation.section_title, pagesLabel(citation)].filter(Boolean).join(" · ");
  return (
    <li className={styles.source}>
      <button
        type="button"
        className={styles.sourceChip}
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((value) => !value)}
      >
        <Quote className={common.iconSmall} aria-hidden />
        <span>{label}</span>
        <SampleBadge item={citation} />
      </button>
      {open && (
        <blockquote id={id} className={styles.excerpt}>
          “{citation.snippet}”
        </blockquote>
      )}
    </li>
  );
}

// The status chip next to "BrandBridge": answered, quoted, not covered, not about this brand.
function statusOf(answer: KnowledgeAnswer): { label: string; tone: "ok" | "muted" } {
  if (answer.status === "ANSWERED") {
    return answer.fallback === "none"
      ? { label: trans("creatorKnowledge.chat.status.answered"), tone: "ok" }
      : { label: trans("knowledge.answer.quoted"), tone: "ok" };
  }
  if (answer.status === "NOT_COVERED") return { label: trans("creatorKnowledge.chat.status.notCovered"), tone: "muted" };
  return { label: trans("creatorKnowledge.chat.status.outOfScope"), tone: "muted" };
}

function AnswerBody({ answer, turnId }: { answer: KnowledgeAnswer; turnId: number }) {
  return (
    <>
      {answer.status === "ANSWERED" && (
        <>
          <p className={styles.text} lang={answer.language === "hi" ? "hi" : "en"}>
            {answer.answer}
          </p>
          <SampleGuidelineNote answer={answer} />
        </>
      )}
      {answer.status === "NOT_COVERED" && (
        <p className={styles.text}>{trans("creatorKnowledge.chat.notCovered")}</p>
      )}
      {answer.status === "OUT_OF_SCOPE" && (
        <div className={common.stackSmall}>
          <p className={styles.text}>{trans("creatorKnowledge.chat.outOfScope")}</p>
          {answer.target && (
            <Link
              to={answer.target === "search" ? paths.dashboard.search : paths.dashboard.opportunities}
              className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.routeButton)}
            >
              {trans(answer.target === "search" ? "knowledge.answer.openSearch" : "knowledge.answer.openOpportunities")}
              <ArrowRight aria-hidden />
            </Link>
          )}
        </div>
      )}
      {answer.citations.length > 0 && (
        <ul className={styles.sources} aria-label={trans("knowledge.answer.sources")}>
          {answer.citations.map((citation, index) => (
            <Source
              key={`${citation.document_id}-${index}`}
              citation={citation}
              id={`knowledge-excerpt-${turnId}-${index}`}
            />
          ))}
        </ul>
      )}
    </>
  );
}

function Bubble({
  side,
  name,
  time,
  badge,
  children,
}: {
  side: "you" | "brandbridge";
  name: string;
  time?: string;
  badge?: { label: string; tone: "ok" | "muted" };
  children: React.ReactNode;
}) {
  const you = side === "you";
  return (
    <li className={mergeClassProp(styles.message, you && styles.messageYou)}>
      <Avatar size="sm" className={styles.avatar}>
        <AvatarFallback className={you ? styles.avatarYou : styles.avatarBrandBridge}>
          {you ? <UserRound aria-hidden className={common.iconSmall} /> : "BB"}
        </AvatarFallback>
      </Avatar>
      <div className={styles.body}>
        <p className={styles.meta}>
          <span className={styles.name}>{name}</span>
          {time && <span>{time}</span>}
          {badge && (
            <Badge variant={badge.tone === "ok" ? "secondary" : "outline"} className={styles.badge}>
              {badge.label}
            </Badge>
          )}
        </p>
        <div className={mergeClassProp(styles.bubble, you && styles.bubbleYou)}>{children}</div>
      </div>
    </li>
  );
}

export function KnowledgeChat({ campaignId, brandName }: { campaignId: string; brandName: string }) {
  const formRef = useRef<HTMLFormElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const schema = useMemo(createSchema, []);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { question: "" } });
  const ask = useApi((signal, question: string) =>
    knowledgeService.ask(signal, {
      question,
      campaign_id: campaignId,
      ...(isConversationsEnabled() && conversationId ? { conversation_id: conversationId } : {}),
    }),
  );
  const limited = ask.error?.status === 429;

  // Keep the newest message in view.
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [turns, ask.isLoading]);

  const send = async (question: string) => {
    const id = Date.now();
    setTurns((items) => [...items, { id, question, askedAt: new Date() }]);
    form.reset({ question: "" });
    const answer = await ask.execute(question);
    if (answer?.conversation_id) setConversationId(answer.conversation_id);
    setTurns((items) => items.map((t) => (t.id === id ? { ...t, answer, failed: !answer } : t)));
  };

  const startNew = () => {
    ask.reset();
    setTurns([]);
    setConversationId(null);
    form.reset({ question: "" });
  };

  const openThread = (thread: KnowledgeConversationHistory) => {
    ask.reset();
    setConversationId(thread.conversation_id);
    setTurns(
      thread.messages.map((m, index) => ({
        id: Date.parse(m.created_at) + index,
        question: m.question,
        askedAt: new Date(m.created_at),
        answer: answerOfMessage(m, thread.conversation_id),
      })),
    );
  };

  const submit = form.handleSubmit(
    ({ question }) => send(question),
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <section className={styles.root} aria-labelledby="knowledge-chat-title">
      <h2 id="knowledge-chat-title" className={common.srOnly}>
        {trans("creatorKnowledge.chat.title", { brand: brandName })}
      </h2>
      <ConversationHistory
        activeId={conversationId}
        campaignId={campaignId}
        refreshKey={`${conversationId ?? ""}:${turns.length}`}
        disabled={ask.isLoading}
        onNew={startNew}
        onOpen={openThread}
        onDeleted={(id) => id === conversationId && startNew()}
      />
      <ScrollArea className={styles.scroll}>
        <ol className={styles.thread} aria-live="polite">
          <Bubble side="brandbridge" name={trans("creatorKnowledge.chat.brandbridge")}>
            <p className={styles.text}>{trans("creatorKnowledge.chat.welcome", { brand: brandName })}</p>
          </Bubble>
          {turns.map((turn) => (
            <TurnView key={turn.id} turn={turn} pending={!turn.answer && !turn.failed} />
          ))}
        </ol>
        <div ref={endRef} />
      </ScrollArea>

      {ask.error && !limited && turns.at(-1)?.failed && (
        <ErrorScreen error={ask.error} message={trans("knowledge.ask.error")} />
      )}
      {limited && (
        <Alert variant="destructive" role="alert">
          <CircleAlert aria-hidden />
          <AlertDescription>{trans("knowledge.ask.limit")}</AlertDescription>
        </Alert>
      )}

      <div className={styles.suggestions}>
        {SUGGESTIONS.map((key) => {
          const text = trans(`creatorKnowledge.chat.suggestions.${key}`);
          return (
            <Button
              key={key}
              type="button"
              variant="outline"
              size="sm"
              className={styles.suggestion}
              disabled={ask.isLoading}
              onClick={() => void send(text)}
            >
              {text}
            </Button>
          );
        })}
      </div>

      <form ref={formRef} onSubmit={submit} noValidate>
        <Controller
          control={form.control}
          name="question"
          render={({ field, fieldState }) => (
            <Field data-invalid={fieldState.invalid || undefined}>
              <FieldLabel htmlFor="knowledge-chat-question" className={common.srOnly}>
                {trans("knowledge.ask.label")}
              </FieldLabel>
              <InputGroup className={styles.composer}>
                <InputGroupTextarea
                  id="knowledge-chat-question"
                  name={field.name}
                  value={field.value}
                  onChange={field.onChange}
                  onBlur={field.onBlur}
                  rows={1}
                  maxLength={500}
                  placeholder={trans("creatorKnowledge.chat.placeholder")}
                  aria-invalid={fieldState.invalid || undefined}
                  aria-describedby="knowledge-chat-question-error"
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      void submit();
                    }
                  }}
                />
                <InputGroupAddon align="inline-end">
                  <InputGroupButton type="submit" size="sm" variant="default" disabled={ask.isLoading}>
                    {ask.isLoading ? <Spinner /> : <Send aria-hidden />}
                    {trans("knowledge.ask.submit")}
                  </InputGroupButton>
                </InputGroupAddon>
              </InputGroup>
              <FormError id="knowledge-chat-question-error" message={fieldState.error?.message} />
            </Field>
          )}
        />
      </form>
      <p className={common.hint}>{trans("creatorKnowledge.chat.privacy")}</p>
    </section>
  );
}

function TurnView({ turn, pending }: { turn: Turn; pending: boolean }) {
  const name = trans("creatorKnowledge.chat.brandbridge");
  return (
    <>
      <Bubble side="you" name={trans("creatorKnowledge.chat.you")} time={timeOf(turn.askedAt)}>
        <p className={styles.text} lang={isHindi(turn.question) ? "hi" : undefined}>
          {turn.question}
        </p>
      </Bubble>
      {pending && (
        <Bubble side="brandbridge" name={name}>
          <p className={mergeClassProp(styles.text, styles.typing)} role="status">
            <Spinner aria-hidden />
            {trans("knowledge.ask.asking")}
          </p>
        </Bubble>
      )}
      {turn.answer && (
        <Bubble side="brandbridge" name={name} time={timeOf(turn.askedAt)} badge={statusOf(turn.answer)}>
          <AnswerBody answer={turn.answer} turnId={turn.id} />
        </Bubble>
      )}
      {turn.failed && (
        <Bubble side="brandbridge" name={name}>
          <p className={styles.text}>{trans("knowledge.ask.error")}</p>
        </Bubble>
      )}
    </>
  );
}
