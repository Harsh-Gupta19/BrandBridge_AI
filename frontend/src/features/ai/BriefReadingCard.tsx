import { Check, Sparkles } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { aiService } from "@/services/Ai/aiService";
import type { BriefField, BriefSuggestion } from "@/services/Ai/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./AiCards.module.scss";

type Current = Partial<Record<BriefField, unknown>>;

const display = (value: BriefSuggestion["value"]): string =>
  Array.isArray(value)
    ? value.join(", ")
    : typeof value === "number"
      ? value.toLocaleString("en-IN")
      : value;

const normalise = (value: unknown): string =>
  Array.isArray(value)
    ? value
        .map((v) => String(v).toLowerCase())
        .sort()
        .join("|")
    : String(value ?? "")
        .replace(/,/g, "")
        .trim()
        .toLowerCase();

/** D08 (Build Manual F6): the AI's reading of the stored brief as suggestions, each with its
 * confidence (Sure / Please check) and the words it came from. Only values that differ from the
 * form are listed. "Use" fills the form field; nothing is saved until the brand saves the step,
 * and the rule-based reading stays when the AI is off. */
export function BriefReadingCard({
  campaignId,
  current,
  onApply,
}: {
  campaignId: string;
  current: Current;
  onApply: (field: BriefField, value: BriefSuggestion["value"]) => void;
}) {
  const reading = useApi(aiService.parseBrief);
  const [used, setUsed] = useState<Set<BriefField>>(new Set());
  const data = reading.data;
  const fresh = (data?.suggestions ?? []).filter(
    (s) => used.has(s.field) || normalise(s.value) !== normalise(current[s.field]),
  );
  const same = (data?.suggestions.length ?? 0) - fresh.length;
  const apply = (suggestion: BriefSuggestion) => {
    onApply(suggestion.field, suggestion.value);
    setUsed((previous) => new Set(previous).add(suggestion.field));
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className={styles.title}>
          <Sparkles aria-hidden className={common.iconSmall} />
          {trans("ai.brief.title")}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stack}>
        <p className={common.mutedText}>{trans("ai.brief.description")}</p>
        <div className={common.rowWrap}>
          <Button
            type="button"
            variant={data ? "outline" : "default"}
            disabled={reading.isLoading}
            onClick={() => {
              setUsed(new Set());
              void reading.execute(campaignId);
            }}
          >
            {reading.isLoading && <Spinner />}
            {trans(reading.isLoading ? "ai.brief.reading" : data ? "ai.brief.again" : "ai.brief.read")}
          </Button>
          {fresh.some((s) => s.sure && !used.has(s.field)) && (
            <Button
              type="button"
              variant="ghost"
              onClick={() => fresh.filter((s) => s.sure && !used.has(s.field)).forEach(apply)}
            >
              {trans("ai.brief.useAllSure")}
            </Button>
          )}
        </div>
        {reading.error && !reading.isLoading && (
          <p className={mergeClassProp(common.mutedText, styles.error)}>{trans("ai.brief.error")}</p>
        )}
        {data && !reading.isLoading && (
          <>
            {fresh.length > 0 ? (
              <ul className={styles.suggestions}>
                {fresh.map((s) => (
                  <li key={s.field} className={styles.suggestion}>
                    <div className={common.stackTight}>
                      <span className={styles.suggestionLabel}>{trans(`ai.brief.fields.${s.field}`)}</span>
                      <span className={styles.suggestionValue}>{display(s.value)}</span>
                      {s.quote && <span className={common.hint}>{trans("ai.brief.fromWords", { words: s.quote })}</span>}
                    </div>
                    <div className={common.row}>
                      <Badge className={s.sure ? common.badgeSuccess : common.badgeWarning}>
                        {trans(s.sure ? "campaign.check.sure" : "campaign.check.pleaseCheck")}
                      </Badge>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={used.has(s.field)}
                        onClick={() => apply(s)}
                      >
                        {used.has(s.field) && <Check aria-hidden />}
                        {trans(used.has(s.field) ? "ai.brief.used" : "ai.brief.use")}
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              data.ai_used && <p className={common.hint}>{trans("ai.brief.nothingNew")}</p>
            )}
            {fresh.length > 0 && same > 0 && <p className={common.hint}>{trans("ai.brief.sameAsPage", { count: same })}</p>}
            {data.target_audience && (
              <p className={common.mutedText}>
                <strong>{trans("ai.brief.audience")}:</strong> {data.target_audience}
              </p>
            )}
            {data.key_messages.length > 0 && (
              <p className={common.mutedText}>
                <strong>{trans("ai.brief.keyMessages")}:</strong> {data.key_messages.join(" · ")}
              </p>
            )}
            {data.unmapped_text.length > 0 && (
              <p className={common.mutedText}>
                <strong>{trans("ai.brief.unmapped")}:</strong> {data.unmapped_text.join(" · ")}
              </p>
            )}
            {data.note && <p className={common.hint}>{data.note}</p>}
          </>
        )}
      </CardContent>
    </Card>
  );
}
