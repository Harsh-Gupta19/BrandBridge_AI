import { isAxiosError } from "axios";
import { FileText, Maximize2, MessageCircle, Minimize2, Send, Sparkles, X } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { projectAssistantService } from "@/services/ProjectAssistant/projectAssistantService";
import type {
  ProjectAnswer,
  ProjectCitation,
  ProjectMeta,
} from "@/services/ProjectAssistant/types";

import styles from "./ProjectAssistant.module.scss";

const THINKING_KEYS = [
  "projectAssistant.thinkingSearching",
  "projectAssistant.thinkingReading",
  "projectAssistant.thinkingWriting",
] as const;

const FALLBACK_SUGGESTION_KEYS = [
  "projectAssistant.suggestionWhat",
  "projectAssistant.suggestionMatching",
  "projectAssistant.suggestionResults",
  "projectAssistant.suggestionDeploy",
] as const;

type Message =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "assistant"; answer: ProjectAnswer; typing: boolean }
  | { id: number; role: "error"; text: string; retry?: string };

// The answer is checked on the server (numbers and sources) before it is sent, so it arrives
// whole; it is then revealed a few words at a time so it reads like a streamed reply.
const WORDS_PER_TICK = 2;
const TICK_MS = 35;
const THINKING_STEP_MS = [0, 1500, 3500];

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Reveals `text` word by word while `active`; calls `onDone` once everything is shown. */
function useTypewriter(text: string, active: boolean, onDone: () => void, onTick: () => void) {
  const tokens = text.split(/(\s+)/);
  const [shown, setShown] = useState(active ? 0 : tokens.length);
  const done = useRef(onDone);
  const tick = useRef(onTick);
  done.current = onDone;
  tick.current = onTick;

  useEffect(() => {
    if (!active) return;
    if (prefersReducedMotion()) {
      setShown(tokens.length);
      done.current();
      return;
    }
    let count = 0;
    const timer = window.setInterval(() => {
      count = Math.min(tokens.length, count + WORDS_PER_TICK * 2);
      setShown(count);
      tick.current();
      if (count >= tokens.length) {
        window.clearInterval(timer);
        done.current();
      }
    }, TICK_MS);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- restart only for a new answer
  }, [text, active]);

  return active ? tokens.slice(0, shown).join("") : text;
}

/** The "Searching the report…" line with its animated dots, advancing through the steps. */
function Thinking() {
  const [step, setStep] = useState(0);
  useEffect(() => {
    const timers = THINKING_STEP_MS.slice(1).map((ms, i) =>
      window.setTimeout(() => setStep(i + 1), ms),
    );
    return () => timers.forEach((t) => window.clearTimeout(t));
  }, []);
  return (
    <div className={styles.thinking} role="status">
      <span className={styles.dots} aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      {trans(THINKING_KEYS[step])}
    </div>
  );
}

function citationLabel(c: ProjectCitation): string {
  if (c.source === "faq") return trans("projectAssistant.sourceFaq");
  const pages =
    c.page_from == null
      ? ""
      : c.page_to && c.page_to !== c.page_from
        ? trans("projectAssistant.pageRange", { from: c.page_from, to: c.page_to })
        : trans("projectAssistant.pageOne", { page: c.page_from });
  return [trans("projectAssistant.sourceReport"), pages, c.section_title ?? ""]
    .filter(Boolean)
    .join(" · ");
}

/** Renders the model's plain text: "- " lines become a list, other lines paragraphs. */
function AnswerText({ text, typing = false }: { text: string; typing?: boolean }) {
  const blocks: Array<{ kind: "p"; text: string } | { kind: "ul"; items: string[] }> = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const bullet = /^[-•*]\s+(.*)$/.exec(line);
    const last = blocks[blocks.length - 1];
    if (bullet) {
      if (last?.kind === "ul") last.items.push(bullet[1]);
      else blocks.push({ kind: "ul", items: [bullet[1]] });
    } else {
      blocks.push({ kind: "p", text: line });
    }
  }
  const caret = typing ? <span className={styles.caret} aria-hidden="true" /> : null;
  return (
    <div className={styles.answerText}>
      {blocks.map((b, i) => {
        const last = i === blocks.length - 1;
        return b.kind === "p" ? (
          <p key={i}>
            {b.text}
            {last && caret}
          </p>
        ) : (
          <ul key={i}>
            {b.items.map((item, j) => (
              <li key={j}>
                {item}
                {last && j === b.items.length - 1 && caret}
              </li>
            ))}
          </ul>
        );
      })}
      {blocks.length === 0 && caret}
    </div>
  );
}

// A message for a failed request: the server's own wording for a too-fast / too-many visitor
// (429), otherwise what went wrong in plain words.
function errorText(error: unknown): string {
  if (!isAxiosError(error)) return trans("projectAssistant.error");
  const status = error.response?.status;
  const detail = error.response?.data?.detail;
  if (status === 429 && typeof detail === "string") return detail;
  if (!error.response || error.code === "ECONNABORTED")
    return trans("projectAssistant.errorOffline");
  if (status === 404) return trans("projectAssistant.errorOff");
  return trans("projectAssistant.errorServer");
}

function dedupeCitations(citations: ProjectCitation[]): ProjectCitation[] {
  const seen = new Set<string>();
  return citations.filter((c) => {
    const key = citationLabel(c);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function BotAnswer({
  answer,
  typing,
  onDone,
  onTick,
  suggestions,
  onAsk,
}: {
  answer: ProjectAnswer;
  typing: boolean;
  onDone: () => void;
  onTick: () => void;
  suggestions: string[];
  onAsk: (question: string) => void;
}) {
  const notFound = answer.status === "NOT_COVERED" || !answer.answer.trim();
  // A generic "not found" from the server is replaced by our own message; a model-written
  // NOT_COVERED answer (it names what the report does describe) is kept and gets the hint too.
  const showServerText = !notFound || (answer.fallback === "none" && !!answer.answer.trim());
  const text = useTypewriter(showServerText ? answer.answer : "", typing, onDone, onTick);
  const citations = dedupeCitations(answer.citations);
  return (
    <div className={styles.messageBot}>
      <span className={styles.author}>{trans("projectAssistant.authorBot")}</span>
      <div className={styles.botBubble}>
        {notFound && !showServerText && (
          <p className={styles.notFoundTitle}>{trans("projectAssistant.notFoundTitle")}</p>
        )}
        {showServerText && <AnswerText text={text} typing={typing} />}
        {!typing && notFound && (
          <div className={styles.notFound}>
            <p>{trans("projectAssistant.notFoundHint")}</p>
            <div className={styles.suggestions}>
              {suggestions.slice(0, 3).map((s) => (
                <button key={s} type="button" className={styles.chip} onClick={() => onAsk(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {!typing && !notFound && answer.fallback === "extractive" && (
          <p className={styles.quoted}>{trans("projectAssistant.quoted")}</p>
        )}
        {!typing && citations.length > 0 && (
          <div className={styles.sources}>
            <span className={styles.sourcesLabel}>{trans("projectAssistant.sources")}</span>
            {citations.map((c, i) => (
              <span key={i} className={styles.source} title={c.snippet}>
                <FileText className="size-3" aria-hidden="true" />
                {citationLabel(c)}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// Floating "Ask about this project" chat, mounted once at the app root so it is available
// before and after sign-in. The conversation lives in component state only (never stored).
export function ProjectAssistant() {
  const [available, setAvailable] = useState(true);
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [meta, setMeta] = useState<ProjectMeta | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const nextId = useRef(1);
  const listRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Ask the server once whether the assistant is on; a 404 hides the bubble.
  useEffect(() => {
    const controller = new AbortController();
    projectAssistantService
      .meta(controller.signal)
      .then(({ data }) => setMeta(data))
      .catch((error: unknown) => {
        if (isAxiosError(error) && error.response?.status === 404) setAvailable(false);
      });
    return () => controller.abort();
  }, []);

  const scrollToEnd = (smooth = true) => {
    const list = listRef.current;
    if (!list) return;
    if (typeof list.scrollTo === "function")
      list.scrollTo({ top: list.scrollHeight, behavior: smooth ? "smooth" : "auto" });
    else list.scrollTop = list.scrollHeight; // jsdom (tests) has no Element.scrollTo
  };

  useEffect(() => {
    scrollToEnd();
  }, [messages, busy]);

  const typing = messages.some((m) => m.role === "assistant" && m.typing);

  const finishTyping = (id?: number) =>
    setMessages((list) =>
      list.map((m) =>
        m.role === "assistant" && m.typing && (id === undefined || m.id === id)
          ? { ...m, typing: false }
          : m,
      ),
    );

  useEffect(() => () => abortRef.current?.abort(), []);

  if (!available) return null;

  const ask = async (text: string) => {
    const q = text.trim();
    if (!q || busy) return;
    if (q.length > 500) {
      setMessages((m) => [
        ...m,
        { id: nextId.current++, role: "error", text: trans("projectAssistant.tooLong") },
      ]);
      return;
    }
    setQuestion("");
    finishTyping(); // a new question shows the previous answer in full at once
    setMessages((m) => [...m, { id: nextId.current++, role: "user", text: q }]);
    setBusy(true);
    abortRef.current = new AbortController();
    try {
      const { data } = await projectAssistantService.ask(q, abortRef.current.signal);
      setMessages((m) => [
        ...m,
        { id: nextId.current++, role: "assistant", answer: data, typing: true },
      ]);
    } catch (error: unknown) {
      setMessages((m) => [
        ...m,
        { id: nextId.current++, role: "error", text: errorText(error), retry: q },
      ]);
    } finally {
      setBusy(false);
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void ask(question);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void ask(question);
    }
    if (event.key === "Escape") setOpen(false);
  };

  const suggestions = meta?.suggestions?.length
    ? meta.suggestions
    : FALLBACK_SUGGESTION_KEYS.map((key) => trans(key));

  return (
    <div className={styles.root}>
      {open && (
        <section
          className={mergeClassProp(styles.panel, expanded && styles.panelExpanded)}
          role="dialog"
          aria-label={trans("projectAssistant.title")}
        >
          <header className={styles.header}>
            <span className={styles.headerIcon} aria-hidden="true">
              <Sparkles className="size-4" />
            </span>
            <div className={styles.headerText}>
              <h2 className={styles.title}>{meta?.title ?? trans("projectAssistant.title")}</h2>
              <p className={styles.subtitle}>{trans("projectAssistant.subtitle")}</p>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={trans(
                expanded ? "projectAssistant.restore" : "projectAssistant.maximize",
              )}
              aria-pressed={expanded}
              onClick={() => setExpanded((v) => !v)}
            >
              {expanded ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={trans("projectAssistant.close")}
              onClick={() => setOpen(false)}
            >
              <X className="size-4" />
            </Button>
          </header>

          <div
            className={styles.messages}
            ref={listRef}
            aria-live="polite"
            aria-busy={busy || typing}
          >
            {messages.length === 0 && (
              <div className={styles.welcome}>
                <p>{meta?.intro}</p>
                <p className={styles.tryLabel}>{trans("projectAssistant.tryAsking")}</p>
                <div className={styles.suggestions}>
                  {suggestions.map((s) => (
                    <button
                      key={s}
                      type="button"
                      className={styles.chip}
                      onClick={() => void ask(s)}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((m) => {
              if (m.role === "user")
                return (
                  <div key={m.id} className={styles.messageUser}>
                    <span className={styles.author}>{trans("projectAssistant.authorUser")}</span>
                    <div className={styles.userBubble}>{m.text}</div>
                  </div>
                );
              if (m.role === "error")
                return (
                  <div key={m.id} className={styles.errorBubble} role="alert">
                    <span>{m.text}</span>
                    {m.retry && (
                      <button
                        type="button"
                        className={styles.retry}
                        disabled={busy}
                        onClick={() => void ask(m.retry ?? "")}
                      >
                        {trans("projectAssistant.retry")}
                      </button>
                    )}
                  </div>
                );
              return (
                <BotAnswer
                  key={m.id}
                  answer={m.answer}
                  typing={m.typing}
                  onDone={() => finishTyping(m.id)}
                  onTick={() => scrollToEnd(false)}
                  suggestions={suggestions}
                  onAsk={(s) => void ask(s)}
                />
              );
            })}

            {busy && <Thinking />}
          </div>

          <form className={styles.form} onSubmit={onSubmit}>
            <Textarea
              // The shared Textarea does not forward refs; the box mounts with the panel.
              autoFocus
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder={trans("projectAssistant.placeholder")}
              rows={2}
              maxLength={500}
              aria-label={trans("projectAssistant.placeholder")}
              className={styles.input}
            />
            <Button
              type="submit"
              size="icon"
              aria-label={trans("projectAssistant.send")}
              disabled={busy || !question.trim()}
            >
              <Send className="size-4" />
            </Button>
          </form>
        </section>
      )}

      <button
        type="button"
        className={styles.launcher}
        aria-label={open ? trans("projectAssistant.close") : trans("projectAssistant.open")}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? <X className="size-6" /> : <MessageCircle className="size-6" />}
      </button>
    </div>
  );
}
