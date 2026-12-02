import { zodResolver } from "@hookform/resolvers/zod";
import { CircleAlert, Send } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { ErrorScreen } from "@/components/ErrorScreen";
import { FormError } from "@/components/FormError";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, FieldLabel } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { knowledgeService } from "@/services/Knowledge/knowledgeService";
import type { KnowledgeAnswer, KnowledgeConversationHistory } from "@/services/Knowledge/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { AnswerCard, type KnowledgeAudience } from "./AnswerCard";
import { ConversationHistory } from "./ConversationHistory";
import { answerOfMessage } from "./conversations";
import { isConversationsEnabled } from "./flags";

import styles from "./AskPanel.module.scss";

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

type Asked = { id: number; question: string; answer: KnowledgeAnswer };

type AskPanelProps = {
  audience: KnowledgeAudience;
  /** Creator campaign page: narrows the answer to this campaign's product. */
  campaignId?: string;
  className?: string;
};

// "Ask your documents": a question box, the latest answer, and this session's earlier ones.
// With VITE_RAG_CONVERSATIONS_ENABLED the thread is saved by the API: a conversation id goes
// with every follow-up, and saved threads can be reopened or deleted. Off, nothing is stored.
export function AskPanel({ audience, campaignId, className }: AskPanelProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const [history, setHistory] = useState<Asked[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const schema = useMemo(createSchema, []);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { question: "" } });
  const fieldId = audience === "creator" ? "knowledge-question-creator" : "knowledge-question";

  const ask = useApi((signal, question: string) =>
    knowledgeService.ask(signal, {
      question,
      ...(campaignId ? { campaign_id: campaignId } : {}),
      ...(isConversationsEnabled() && conversationId ? { conversation_id: conversationId } : {}),
    }),
  );

  const startNew = () => {
    ask.reset();
    setHistory([]);
    setConversationId(null);
    form.reset({ question: "" });
  };

  // A saved thread's messages, newest first like this session's own list.
  const openThread = (thread: KnowledgeConversationHistory) => {
    ask.reset();
    setConversationId(thread.conversation_id);
    setHistory(
      thread.messages
        .map((m) => ({ id: Date.parse(m.created_at), question: m.question, answer: answerOfMessage(m, thread.conversation_id) }))
        .reverse(),
    );
  };

  const submit = form.handleSubmit(
    async ({ question }) => {
      const answer = await ask.execute(question);
      if (answer) {
        if (answer.conversation_id) setConversationId(answer.conversation_id);
        setHistory((items) => [{ id: Date.now(), question, answer }, ...items]);
        form.reset({ question: "" });
      }
    },
    () => focusFirstInvalid(formRef.current),
  );

  const limited = ask.error?.status === 429;
  const [latest, ...earlier] = history;

  return (
    <section className={mergeClassProp(styles.root, className)} aria-labelledby={`${fieldId}-title`}>
      <h2 id={`${fieldId}-title`} className={common.sectionHeading}>
        {trans(audience === "creator" ? "knowledge.ask.creatorTitle" : "knowledge.ask.brandTitle")}
      </h2>
      {audience === "creator" && <p className={common.hint}>{trans("knowledge.ask.creatorHint")}</p>}

      <ConversationHistory
        activeId={conversationId}
        campaignId={campaignId}
        refreshKey={`${conversationId ?? ""}:${history.length}`}
        disabled={ask.isLoading}
        onNew={startNew}
        onOpen={openThread}
        onDeleted={(id) => id === conversationId && startNew()}
      />

      <form ref={formRef} onSubmit={submit} noValidate className={common.stackSmall}>
        <Controller
          control={form.control}
          name="question"
          render={({ field, fieldState }) => (
            <Field data-invalid={fieldState.invalid || undefined}>
              <FieldLabel htmlFor={fieldId}>{trans("knowledge.ask.label")}</FieldLabel>
              <Textarea
                id={fieldId}
                name={field.name}
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
                rows={2}
                maxLength={500}
                className={styles.input}
                placeholder={trans(
                  audience === "creator"
                    ? "knowledge.ask.creatorPlaceholder"
                    : "knowledge.ask.brandPlaceholder",
                )}
                aria-invalid={fieldState.invalid || undefined}
                aria-describedby={`${fieldId}-error`}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void submit();
                  }
                }}
              />
              <FormError id={`${fieldId}-error`} message={fieldState.error?.message} />
            </Field>
          )}
        />
        {limited && (
          <Alert variant="destructive" role="alert">
            <CircleAlert aria-hidden />
            <AlertDescription>{trans("knowledge.ask.limit")}</AlertDescription>
          </Alert>
        )}
        <Button type="submit" disabled={ask.isLoading} className={styles.submit}>
          {ask.isLoading ? <Spinner /> : <Send aria-hidden />}
          {trans("knowledge.ask.submit")}
        </Button>
      </form>

      {ask.isLoading && (
        <p className={common.hint} role="status">
          {trans("knowledge.ask.asking")}
        </p>
      )}
      {ask.error && !limited && (
        <ErrorScreen
          error={ask.error}
          message={trans("knowledge.ask.error")}
          onRetry={() => void submit()}
        />
      )}

      {latest && <AnswerCard question={latest.question} answer={latest.answer} audience={audience} />}
      {earlier.length > 0 && (
        <div className={common.stackSmall}>
          <p className={common.eyebrow}>{trans("knowledge.ask.history")}</p>
          {earlier.map((item) => (
            <AnswerCard key={item.id} question={item.question} answer={item.answer} audience={audience} />
          ))}
        </div>
      )}
    </section>
  );
}
