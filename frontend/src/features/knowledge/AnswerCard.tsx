import { ArrowRight, Quote } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { trans } from "@/i18n";
import type { KnowledgeAnswer, KnowledgeCitation } from "@/services/Knowledge/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { SampleBadge, SampleGuidelineNote } from "./SampleGuideline";

import styles from "./AnswerCard.module.scss";

export type KnowledgeAudience = "brand" | "creator";

type AnswerCardProps = {
  question: string;
  answer: KnowledgeAnswer;
  audience: KnowledgeAudience;
};

// The `lang` attribute lets the browser pick a Devanagari font and hyphenate correctly.
const langOf = (answer: KnowledgeAnswer) => (answer.language === "hi" ? "hi" : "en");

function pagesLabel(citation: KnowledgeCitation): string | null {
  const { page_from: from, page_to: to } = citation;
  if (!from) return null;
  return to && to !== from
    ? trans("knowledge.answer.pages", { from, to })
    : trans("knowledge.answer.page", { page: from });
}

function citationLabel(citation: KnowledgeCitation): string {
  return [citation.title, citation.section_title, pagesLabel(citation)].filter(Boolean).join(" · ");
}

// A source chip: hover shows the excerpt (title), a click / tap / Enter shows it below.
function CitationChip({ citation, index }: { citation: KnowledgeCitation; index: number }) {
  const [open, setOpen] = useState(false);
  const label = citationLabel(citation);
  const snippetId = `knowledge-snippet-${citation.document_id}-${index}`;
  return (
    <li className={styles.citation}>
      <button
        type="button"
        className={styles.citationChip}
        title={citation.snippet}
        aria-expanded={open}
        aria-controls={snippetId}
        aria-label={trans(open ? "knowledge.answer.hideExcerpt" : "knowledge.answer.showExcerpt", {
          source: label,
        })}
        onClick={() => setOpen((value) => !value)}
      >
        <Quote className={common.iconSmall} aria-hidden />
        <span>{label}</span>
        <SampleBadge item={citation} />
      </button>
      {open && (
        <p id={snippetId} className={styles.snippet}>
          {citation.snippet}
        </p>
      )}
    </li>
  );
}

function RouteButton({ answer }: { answer: KnowledgeAnswer }) {
  const toSearch = answer.target === "search";
  return (
    <div className={common.stackSmall}>
      <p className={common.mutedText}>
        {trans(toSearch ? "knowledge.answer.searchHint" : "knowledge.answer.opportunitiesHint")}
      </p>
      <Link
        to={toSearch ? paths.dashboard.search : paths.dashboard.opportunities}
        className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.routeButton)}
      >
        {trans(toSearch ? "knowledge.answer.openSearch" : "knowledge.answer.openOpportunities")}
        <ArrowRight aria-hidden />
      </Link>
    </div>
  );
}

// One question and its answer: the text, sources, and what to do when the documents can't help.
export function AnswerCard({ question, answer, audience }: AnswerCardProps) {
  const quoted = answer.fallback !== "none" && answer.status === "ANSWERED";
  return (
    <article className={styles.root} aria-live="polite">
      <p className={styles.question} lang={/[ऀ-ॿ]/.test(question) ? "hi" : undefined}>
        {question}
      </p>

      {answer.status === "ANSWERED" && (
        <div className={common.stackSmall}>
          {quoted && (
            <Badge variant="outline" className={styles.quotedBadge}>
              {trans("knowledge.answer.quoted")}
            </Badge>
          )}
          <p className={styles.answerText} lang={langOf(answer)}>
            {answer.answer}
          </p>
          <SampleGuidelineNote answer={answer} />
        </div>
      )}

      {answer.status === "NOT_COVERED" && (
        <p className={styles.notice}>
          {trans(
            audience === "creator"
              ? "knowledge.answer.notCoveredCreator"
              : "knowledge.answer.notCoveredBrand",
          )}
        </p>
      )}

      {answer.status === "OUT_OF_SCOPE" &&
        (answer.target ? (
          <RouteButton answer={answer} />
        ) : (
          <p className={styles.notice}>{trans("knowledge.answer.outOfScope")}</p>
        ))}

      {answer.citations.length > 0 && (
        <section aria-label={trans("knowledge.answer.sources")} className={common.stackTight}>
          <p className={common.eyebrow}>{trans("knowledge.answer.sources")}</p>
          <ul className={styles.citations}>
            {answer.citations.map((citation, index) => (
              <CitationChip
                key={`${citation.document_id}-${index}`}
                citation={citation}
                index={index}
              />
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
