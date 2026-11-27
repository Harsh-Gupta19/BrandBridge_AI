import { Plus, Sparkles, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { DELIVERABLES, deliverableLabel } from "@/features/campaigns/campaignFlow";
import { trans } from "@/i18n";
import {
  COLLABORATION_MODELS,
  type CollaborationModel,
  type DealTerms,
} from "@/features/matching/dealTerms";
import { type Campaign, Deliverable, type DeliverableCount } from "@/services/Campaigns/types";
import common from "@/common.module.scss";

import styles from "./DealTermsCard.module.scss";

interface DealTermsCardProps {
  campaign: Campaign;
  value: DealTerms;
  onChange: (next: DealTerms) => void;
}

/** D08 deal terms (VITE_MATCHING_V2_ENABLED): the deal type, deliverables with counts and the
 * strict budget, plus what the brief was read as. Counts read from the brief are only
 * suggestions until the brand uses them. */
export function DealTermsCard({ campaign, value, onChange }: DealTermsCardProps) {
  const suggestions = campaign.deliverable_suggestions ?? [];
  const modelHint = campaign.collaboration_model_suggestion;
  const suggestedModel = COLLABORATION_MODELS.find((model) => model === modelHint?.value);
  const intents = campaign.intent_reading?.wanted ?? [];
  const used = new Set(value.deliverables.map((d) => d.content_type));
  const free = DELIVERABLES.filter((d) => !used.has(d.value));
  const set = (patch: Partial<DealTerms>) => onChange({ ...value, ...patch });
  const setLine = (index: number, patch: Partial<DeliverableCount>) =>
    set({ deliverables: value.deliverables.map((d, i) => (i === index ? { ...d, ...patch } : d)) });
  const listed = (lines: DeliverableCount[]) =>
    lines.map((d) => `${d.count} × ${deliverableLabel(d.content_type)}`).join(", ");

  return (
    <Card>
      <CardHeader>
        <CardTitle>{trans("matching.terms.title")}</CardTitle>
        <CardDescription>{trans("matching.terms.help")}</CardDescription>
      </CardHeader>
      <CardContent className={styles.body}>
        {intents.length > 0 && (
          <p className={styles.reading}>
            <Sparkles aria-hidden className={common.iconSmall} />
            {trans("matching.terms.intentReading", {
              intents: intents.slice(0, 3).map((i) => i.name).join(", "),
            })}
          </p>
        )}

        <label className={styles.field}>
          <span className={styles.label}>{trans("matching.terms.model")}</span>
          <Select
            value={value.collaboration_model || undefined}
            onValueChange={(model) => set({ collaboration_model: model as CollaborationModel })}
          >
            <SelectTrigger aria-label={trans("matching.terms.model")} className={styles.select}>
              <SelectValue placeholder={trans("matching.terms.modelPlaceholder")} />
            </SelectTrigger>
            <SelectContent>
              {COLLABORATION_MODELS.map((model) => (
                <SelectItem key={model} value={model}>
                  {trans(`matching.terms.models.${model}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        {suggestedModel && value.collaboration_model !== suggestedModel && (
          <div className={styles.suggestion}>
            <span>
              {trans("matching.terms.modelSuggested", {
                model: trans(`matching.terms.models.${suggestedModel}`),
                words: modelHint?.source_span ?? "",
              })}
            </span>
            <Button size="sm" variant="outline" onClick={() => set({ collaboration_model: suggestedModel })}>
              {trans("matching.terms.useModel")}
            </Button>
          </div>
        )}

        <div className={styles.field}>
          <span className={styles.label}>{trans("matching.terms.deliverables")}</span>
          {suggestions.length > 0 && (
            <div className={styles.suggestion}>
              <span>{trans("matching.terms.suggested", { list: listed(suggestions) })}</span>
              <Button size="sm" variant="outline" onClick={() => set({ deliverables: suggestions })}>
                {trans("matching.terms.useSuggested")}
              </Button>
            </div>
          )}
          <ul className={styles.lines}>
            {value.deliverables.map((line, index) => (
              <li key={line.content_type} className={styles.line}>
                <Select
                  value={line.content_type}
                  onValueChange={(type) => setLine(index, { content_type: type as Deliverable })}
                >
                  <SelectTrigger aria-label={trans("matching.terms.deliverable")} className={styles.select}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {DELIVERABLES.filter((d) => d.value === line.content_type || !used.has(d.value)).map(
                      (d) => (
                        <SelectItem key={d.value} value={d.value}>
                          {trans(d.labelKey)}
                        </SelectItem>
                      ),
                    )}
                  </SelectContent>
                </Select>
                <Input
                  type="number"
                  min={1}
                  max={20}
                  className={styles.count}
                  aria-label={trans("matching.terms.count")}
                  value={line.count}
                  onChange={(event) =>
                    setLine(index, {
                      count: Math.max(1, Math.min(20, Number(event.target.value) || 1)),
                    })
                  }
                />
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label={trans("matching.terms.remove", {
                    name: deliverableLabel(line.content_type),
                  })}
                  onClick={() => set({ deliverables: value.deliverables.filter((_, i) => i !== index) })}
                >
                  <X aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
          {free.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              className={styles.add}
              onClick={() =>
                set({ deliverables: [...value.deliverables, { content_type: free[0].value, count: 1 }] })
              }
            >
              <Plus aria-hidden />
              {trans("matching.terms.add")}
            </Button>
          )}
        </div>

        <label className={styles.toggle}>
          <Switch
            checked={value.strict_budget}
            onCheckedChange={(on) => set({ strict_budget: on })}
            aria-label={trans("matching.terms.strict")}
          />
          <span className={common.stackTight}>
            <span className={styles.label}>{trans("matching.terms.strict")}</span>
            <span className={common.hint}>{trans("matching.terms.strictHelp")}</span>
          </span>
        </label>
      </CardContent>
    </Card>
  );
}
