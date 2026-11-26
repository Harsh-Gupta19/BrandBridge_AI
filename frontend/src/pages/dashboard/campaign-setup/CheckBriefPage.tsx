import { zodResolver } from "@hookform/resolvers/zod";
import {
  CircleAlert,
  CircleCheck,
  CirclePause,
  Plus,
  Quote,
  Scale,
  TriangleAlert,
  X,
} from "lucide-react";
import { type ReactNode, useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { PlatformIcon } from "@/components/PlatformIcon";
import { SetupRailColumns } from "@/components/setup/SetupRailColumns";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  CAMPAIGN_LANGUAGES,
  CAMPAIGN_PLATFORMS,
  DELIVERABLES,
  EXTRACTED_FIELD_KEYS,
  GEOGRAPHIES,
  OBJECTIVES,
  SURE_CONFIDENCE,
} from "@/features/campaigns/campaignFlow";
import { BriefReadingCard } from "@/features/ai/BriefReadingCard";
import { isAiChainsEnabled } from "@/features/ai/flags";
import { rulesFrom, toPolicyWrites } from "@/features/campaigns/competitorRules";
import { useCampaignFlow, useSaveCampaign } from "@/features/campaigns/useCampaignFlow";
import { categoryLabel, languageLabel } from "@/features/creators/setup/catalog";
import {
  categoryChoices,
  toTaxonomyIds,
  useCategoryOptions,
} from "@/features/taxonomy/categories";
import { platformName } from "@/features/creators/setup/catalog";
import { trans } from "@/i18n";
import type { BriefField, BriefSuggestion } from "@/services/Ai/types";
import {
  type Campaign,
  CampaignObjective,
  CampaignStep,
  Deliverable,
  type ExtractedField,
} from "@/services/Campaigns/types";
import { Platform } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { dealTermsFrom } from "@/features/matching/dealTerms";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { CompetitorRulesCard } from "./CompetitorRulesCard";
import { DealTermsCard } from "./DealTermsCard";

import styles from "./CheckBriefPage.module.scss";

const wholeNumber = zod
  .string()
  .trim()
  .refine((value) => !value || /^\d+$/.test(value.replace(/,/g, "")), {
    message: trans("campaign.check.validation.number"),
  });

const toNumber = (value: string) => (value.trim() ? Number(value.replace(/,/g, "")) : null);

function createCheckSchema() {
  return zod
    .object({
      title: zod.string().trim().min(1, trans("campaign.describe.validation.nameRequired")).max(120),
      objective: zod.string(),
      budget_min: wholeNumber,
      budget_max: wholeNumber,
      starts_on: zod.string(),
      ends_on: zod.string(),
      content_types: zod.array(zod.nativeEnum(Deliverable)),
      platforms: zod.array(zod.nativeEnum(Platform)),
      geographies: zod.array(zod.string()),
      languages: zod.array(zod.string()),
      target_age_min: wholeNumber,
      target_age_max: wholeNumber,
      min_followers: wholeNumber,
      max_rate_inr: wholeNumber,
      preferred_categories: zod.array(zod.string()),
      mandatory_constraints: zod.array(zod.string().trim().min(1).max(120)),
      exclusivity_days: wholeNumber,
      exclusivity_scope: zod.string().trim().max(120),
      is_discoverable: zod.boolean(),
    })
    .superRefine((values, context) => {
      const min = toNumber(values.budget_min);
      const max = toNumber(values.budget_max);
      if (min != null && max != null && min > max) {
        context.addIssue({ code: "custom", path: ["budget_min"], message: trans("campaign.check.validation.budgetOrder") });
      }
      if (values.starts_on && values.ends_on && values.starts_on > values.ends_on) {
        context.addIssue({ code: "custom", path: ["ends_on"], message: trans("campaign.check.validation.datesOrder") });
      }
      const ageMin = toNumber(values.target_age_min);
      const ageMax = toNumber(values.target_age_max);
      if (ageMin != null && ageMax != null && ageMin > ageMax) {
        context.addIssue({ code: "custom", path: ["target_age_min"], message: trans("campaign.check.validation.ageOrder") });
      }
      const rate = toNumber(values.max_rate_inr);
      if (rate != null && max != null && rate > max) {
        context.addIssue({ code: "custom", path: ["max_rate_inr"], message: trans("campaign.check.validation.rateOverBudget") });
      }
    });
}

type CheckValues = zod.infer<ReturnType<typeof createCheckSchema>>;

const text = (value: number | null) => (value == null ? "" : String(value));

function defaultsFrom(campaign: Campaign): CheckValues {
  const r = campaign.requirements;
  return {
    title: campaign.title,
    objective: campaign.objective ?? "",
    budget_min: text(campaign.budget_min),
    budget_max: text(campaign.budget_max),
    starts_on: campaign.starts_on ?? "",
    ends_on: campaign.ends_on ?? "",
    content_types: r.content_types,
    platforms: r.platforms,
    geographies: r.geographies,
    languages: r.languages,
    target_age_min: text(r.target_age_min),
    target_age_max: text(r.target_age_max),
    min_followers: text(r.min_followers),
    max_rate_inr: text(r.max_rate_inr),
    // Older category words are shown, and saved, as the taxonomy term they now mean.
    preferred_categories: toTaxonomyIds(r.preferred_categories ?? []).ids,
    mandatory_constraints: r.mandatory_constraints ?? [],
    exclusivity_days: text(r.exclusivity_days ?? null),
    exclusivity_scope: r.exclusivity_scope ?? "",
    is_discoverable: campaign.is_discoverable ?? true,
  };
}

const isSure = (campaign: Campaign, field: ExtractedField) =>
  (campaign.extraction.find((entry) => entry.field === field)?.confidence ?? 0) >= SURE_CONFIDENCE;

/**
 * One line of "Who can be matched" / "Preferences and terms": the label, the value (editable in
 * place) with the words it came from, and Sure / Please check. `badge` replaces the confidence,
 * e.g. "Not set" or "From you".
 */
function UnderstoodRow({
  field,
  campaign,
  label,
  htmlFor,
  badge,
  note,
  required,
  children,
}: {
  field?: ExtractedField;
  campaign: Campaign;
  label?: string;
  /** Needed before the brief can be confirmed. */
  required?: boolean;
  htmlFor?: string;
  badge?: ReactNode;
  note?: ReactNode;
  children: ReactNode;
}) {
  const extraction = field ? campaign.extraction.find((entry) => entry.field === field) : undefined;
  const sure = field ? isSure(campaign, field) : true;
  return (
    <li className={mergeClassProp(styles.row, !badge && !sure && styles.rowCheck)}>
      <FieldLabel htmlFor={htmlFor} className={styles.rowLabel}>
        {label ?? (field ? trans(EXTRACTED_FIELD_KEYS[field]) : "")}
        {required ? <RequiredMark /> : null}
      </FieldLabel>
      <div className={styles.rowValue}>
        {children}
        {note ?? (
          <p className={styles.sourceSpan}>
            {extraction?.source_span ? (
              <>
                <Quote className={common.iconSmall} aria-hidden />
                {trans("campaign.check.fromWords", { words: extraction.source_span })}
              </>
            ) : (
              trans("campaign.check.notInBrief")
            )}
          </p>
        )}
      </div>
      <div className={styles.rowBadge}>
        {badge ??
          (sure ? (
            <Badge className={common.badgeSuccess}>
              <CircleCheck aria-hidden />
              {trans("campaign.check.sure")}
            </Badge>
          ) : (
            <Badge className={common.badgeWarning}>
              <CircleAlert aria-hidden />
              {trans("campaign.check.pleaseCheck")}
            </Badge>
          ))}
      </div>
    </li>
  );
}

/** The brief with the words we read marked: green when sure, amber when please check. */
function BriefWordForWord({ campaign }: { campaign: Campaign }) {
  const marks = campaign.extraction
    .filter((entry) => entry.source_span)
    .flatMap((entry) =>
      entry.source_span!.split(" … ").map((words) => ({
        start: campaign.raw_brief.indexOf(words),
        length: words.length,
        sure: entry.confidence >= SURE_CONFIDENCE,
      })),
    )
    .filter((mark) => mark.start >= 0)
    .sort((a, b) => a.start - b.start);
  const parts: ReactNode[] = [];
  let at = 0;
  for (const mark of marks) {
    if (mark.start < at) continue;
    parts.push(campaign.raw_brief.slice(at, mark.start));
    parts.push(
      <mark key={mark.start} className={mark.sure ? styles.markSure : styles.markCheck}>
        {campaign.raw_brief.slice(mark.start, mark.start + mark.length)}
      </mark>,
    );
    at = mark.start + mark.length;
  }
  parts.push(campaign.raw_brief.slice(at));
  return <p className={styles.brief}>{parts}</p>;
}

// D08 · Check the brief. Must-haves ("Who can be matched") and preferences and terms, each with
// the words it came from and whether we are sure; who counts as a competitor; whether creators
// can find the campaign. "Confirm and continue" saves all of it (PARSED → READY) and opens D09.
export function CheckBriefPage() {
  const { campaign, goToStep } = useCampaignFlow();
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(createCheckSchema, []);
  const save = useSaveCampaign((saved) => goToStep(CampaignStep.Shortlist, saved.id));
  const form = useForm<CheckValues>({
    resolver: zodResolver(schema),
    defaultValues: campaign ? defaultsFrom(campaign) : undefined,
  });
  const values = form.watch();
  const categoryOptions = useCategoryOptions();
  // Competitors named in the brief arrive as rules; the brand sets how strict each one is.
  const [rules, setRules] = useState(() => rulesFrom(campaign));
  const [newRule, setNewRule] = useState("");
  // Matching v3.1 (VITE_MATCHING_V2_ENABLED): the deal terms the matching reads.
  const matchingOn = isMatchingV2Enabled();
  const [terms, setTerms] = useState(() => (campaign ? dealTermsFrom(campaign) : null));

  if (!campaign) return null;

  const needsCheck = campaign.extraction.filter((entry) => entry.confidence < SURE_CONFIDENCE).length;
  const missing = [
    !values.budget_max && !values.budget_min ? trans("campaign.check.missing.budget") : null,
    !values.starts_on || !values.ends_on ? trans("campaign.check.missing.dates") : null,
    !values.content_types.length ? trans("campaign.check.missing.deliverables") : null,
  ].filter((reason): reason is string => Boolean(reason));
  const languageSpan = campaign.extraction.find((entry) => entry.field === "languages")?.source_span ?? "";
  const askEnglish = /preferred|ideally|if possible/i.test(languageSpan) && !values.languages.includes("en");
  const tickedDeliverables = campaign.content_formats.length > 0;

  const submit = form.handleSubmit(
    (current) =>
      void save.execute({
        step: CampaignStep.CheckBrief,
        check: {
          title: current.title.trim(),
          objective: (current.objective || null) as CampaignObjective | null,
          budget_min: toNumber(current.budget_min),
          budget_max: toNumber(current.budget_max),
          starts_on: current.starts_on || null,
          ends_on: current.ends_on || null,
          requirements: {
            ...campaign.requirements,
            platforms: current.platforms,
            content_types: current.content_types,
            geographies: current.geographies,
            languages: current.languages,
            target_age_min: toNumber(current.target_age_min),
            target_age_max: toNumber(current.target_age_max),
            min_followers: toNumber(current.min_followers),
            max_rate_inr: toNumber(current.max_rate_inr),
            preferred_categories: current.preferred_categories,
            mandatory_constraints: current.mandatory_constraints,
            exclusivity_days: toNumber(current.exclusivity_days),
            exclusivity_scope: current.exclusivity_scope || null,
            ...(matchingOn && terms
              ? {
                  collaboration_model: terms.collaboration_model || null,
                  deliverables: terms.deliverables,
                  strict_budget: terms.strict_budget,
                  // The server keeps content types in step with the deliverables.
                  ...(terms.deliverables.length
                    ? { content_types: [...new Set(terms.deliverables.map((d) => d.content_type))] }
                    : {}),
                }
              : {}),
          },
          is_discoverable: current.is_discoverable,
        },
        competitors: toPolicyWrites(rules),
      }),
    () => focusFirstInvalid(formRef.current),
  );

  const numberInput = (name: keyof CheckValues, id: string, prefix?: string, placeholder?: string) => (
    <Controller
      control={form.control}
      name={name}
      render={({ field, fieldState }) => (
        <div className={common.stackTight}>
          <InputGroup>
            {prefix ? (
              <InputGroupAddon>
                <InputGroupText>{prefix}</InputGroupText>
              </InputGroupAddon>
            ) : null}
            <InputGroupInput
              id={id}
              name={field.name}
              value={field.value as string}
              onChange={field.onChange}
              onBlur={field.onBlur}
              inputMode="numeric"
              placeholder={placeholder}
              aria-invalid={fieldState.invalid || undefined}
              aria-describedby={`${id}-error`}
            />
          </InputGroup>
          <FormError id={`${id}-error`} message={fieldState.error?.message} />
        </div>
      )}
    />
  );

  const chips = (
    name: "geographies" | "languages" | "preferred_categories",
    options: string[],
    label: (value: string) => string,
  ) => (
    <Controller
      control={form.control}
      name={name}
      render={({ field }) => (
        <ToggleGroup
          type="multiple"
          variant="outline"
          size="sm"
          value={field.value}
          onValueChange={field.onChange}
          className={styles.chips}
        >
          {[...new Set([...options, ...field.value])].map((value) => (
            <ToggleGroupItem key={value} value={value}>
              {label(value)}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      )}
    />
  );

  // F6: an AI suggestion fills one form field; numbers go in as text, like typing them.
  const applyAiReading = (field: BriefField, value: BriefSuggestion["value"]) =>
    form.setValue(field, (typeof value === "number" ? String(value) : value) as never, {
      shouldDirty: true,
      shouldValidate: true,
    });

  const addRule = () => {
    const rule = newRule.trim();
    if (!rule) return;
    form.setValue("mandatory_constraints", [...values.mandatory_constraints, rule], { shouldDirty: true });
    setNewRule("");
  };

  return (
    <SetupRailColumns
      rail={
        <>
          <Card size="sm" className={styles.nothingYet}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <CirclePause className={styles.nothingYetIcon} aria-hidden />
                {trans("campaign.check.nothingTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stack}>
              <ul className={styles.dashList}>
                <li>{trans("campaign.check.nothing.filtered")}</li>
                <li>{trans("campaign.check.nothing.matched")}</li>
                <li>{trans("campaign.check.nothing.told")}</li>
              </ul>
              <p className={common.hint}>{trans("campaign.check.nothingBody")}</p>
            </CardContent>
          </Card>
          <Card size="sm">
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Scale className={common.iconMuted} aria-hidden />
                {trans("campaign.check.howTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stack}>
              <ul className={styles.howList}>
                {(["quoted", "known", "hedge"] as const).map((key) => (
                  <li key={key}>{trans(`campaign.check.how.${key}`)}</li>
                ))}
              </ul>
              <p className={styles.legend}>
                <Badge className={common.badgeSuccess}>{trans("campaign.check.sure")}</Badge>
                <span className={common.hint}>{trans("campaign.check.legendSure")}</span>
                <Badge className={common.badgeWarning}>{trans("campaign.check.pleaseCheck")}</Badge>
                <span className={common.hint}>{trans("campaign.check.legendCheck")}</span>
              </p>
            </CardContent>
          </Card>
          <Card size="sm">
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Quote className={common.iconMuted} aria-hidden />
                {trans("campaign.check.wordForWord")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <BriefWordForWord campaign={campaign} />
            </CardContent>
          </Card>
        </>
      }
    >
      <p className={styles.statusLine}>
        {campaign.confirmed_at ? (
          <Badge className={common.badgeSuccess}>
            <CircleCheck aria-hidden />
            {trans("campaign.check.confirmedBadge")}
          </Badge>
        ) : (
          <Badge className={common.badgeWarning}>
            <CircleAlert aria-hidden />
            {trans("campaign.check.notConfirmedBadge")}
          </Badge>
        )}
        <span className={common.hint}>
          {needsCheck === 0
            ? trans("campaign.check.allSure")
            : needsCheck === 1
              ? trans("campaign.check.needsCheckOne")
              : trans("campaign.check.needsCheck", { count: needsCheck })}
        </span>
      </p>

      {isAiChainsEnabled() && (
        <BriefReadingCard campaignId={campaign.id} current={values} onApply={applyAiReading} />
      )}

      <form ref={formRef} id="check-form" onSubmit={submit} noValidate className={common.stackLarge}>
        <Controller
          control={form.control}
          name="title"
          render={({ field, fieldState }) => (
            <Field data-invalid={fieldState.invalid || undefined} className={styles.titleField}>
              <FieldLabel htmlFor="check-title">
                {trans("campaign.check.title")}
                <RequiredMark />
              </FieldLabel>
              <Input
                id="check-title"
                name={field.name}
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
                aria-invalid={fieldState.invalid || undefined}
                aria-describedby="check-title-error"
              />
              <FormError id="check-title-error" message={fieldState.error?.message} />
            </Field>
          )}
        />

        <Card className={common.cardRoomy}>
          <CardHeader className={styles.sectionHeader}>
            <div className={common.stackTight}>
              <CardTitle className={common.cardTitle}>{trans("campaign.check.mustTitle")}</CardTitle>
              <CardDescription>{trans("campaign.check.mustBody")}</CardDescription>
            </div>
            <Badge variant="outline">{trans("campaign.check.fieldsCount", { count: 7 })}</Badge>
          </CardHeader>
          <CardContent>
            <ul className={styles.rows}>
              <UnderstoodRow field="geographies" campaign={campaign}>
                {chips("geographies", GEOGRAPHIES, (value) => value)}
              </UnderstoodRow>

              <UnderstoodRow field="languages" campaign={campaign}>
                {chips("languages", CAMPAIGN_LANGUAGES, languageLabel)}
                {askEnglish ? (
                  <Alert className={styles.ambiguous}>
                    <TriangleAlert aria-hidden />
                    <AlertTitle>{trans("campaign.check.preferredTitle")}</AlertTitle>
                    <AlertDescription className={styles.ambiguousBody}>
                      <span>{trans("campaign.check.preferredBody")}</span>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          form.setValue("languages", [...values.languages, "en"], { shouldDirty: true })
                        }
                      >
                        <Plus data-icon="inline-start" />
                        {trans("campaign.check.addEnglish")}
                      </Button>
                    </AlertDescription>
                  </Alert>
                ) : null}
              </UnderstoodRow>

              <UnderstoodRow field="max_rate" campaign={campaign} htmlFor="max_rate_inr">
                <div className={styles.single}>
                  {numberInput("max_rate_inr", "max_rate_inr", "₹", trans("campaign.check.noCap"))}
                </div>
              </UnderstoodRow>

              <UnderstoodRow field="dates" campaign={campaign} label={trans("campaign.check.goesLive")} htmlFor="starts_on" required>
                <div className={styles.pair}>
                  {(["starts_on", "ends_on"] as const).map((name) => (
                    <Controller
                      key={name}
                      control={form.control}
                      name={name}
                      render={({ field, fieldState }) => (
                        <div className={common.stackTight}>
                          <InputGroup>
                            <InputGroupAddon>
                              <InputGroupText>
                                {name === "starts_on" ? trans("campaign.check.startsOn") : trans("campaign.check.endsOn")}
                              </InputGroupText>
                            </InputGroupAddon>
                            <InputGroupInput
                              id={name}
                              type="date"
                              name={field.name}
                              value={field.value}
                              onChange={field.onChange}
                              onBlur={field.onBlur}
                              aria-invalid={fieldState.invalid || undefined}
                              aria-describedby={`${name}-error`}
                            />
                          </InputGroup>
                          <FormError id={`${name}-error`} message={fieldState.error?.message} />
                        </div>
                      )}
                    />
                  ))}
                </div>
              </UnderstoodRow>

              <UnderstoodRow field="audience_age" campaign={campaign} htmlFor="target_age_min">
                <div className={styles.pair}>
                  {numberInput("target_age_min", "target_age_min", trans("campaign.check.ageMin"))}
                  {numberInput("target_age_max", "target_age_max", trans("campaign.check.ageMax"))}
                </div>
              </UnderstoodRow>

              <UnderstoodRow field="platforms" campaign={campaign}>
                <Controller
                  control={form.control}
                  name="platforms"
                  render={({ field }) => (
                    <ToggleGroup
                      type="multiple"
                      variant="outline"
                      size="sm"
                      value={field.value}
                      onValueChange={(value) => field.onChange(value as Platform[])}
                      className={styles.chips}
                    >
                      {CAMPAIGN_PLATFORMS.map((platform) => (
                        <ToggleGroupItem key={platform} value={platform}>
                          <PlatformIcon platform={platform} size="sm" />
                          {platformName(platform)}
                        </ToggleGroupItem>
                      ))}
                    </ToggleGroup>
                  )}
                />
              </UnderstoodRow>

              <UnderstoodRow
                field="min_followers"
                campaign={campaign}
                htmlFor="min_followers"
                badge={values.min_followers ? undefined : <Badge variant="outline">{trans("campaign.check.notSet")}</Badge>}
                note={
                  values.min_followers ? undefined : (
                    <p className={styles.sourceSpan}>{trans("campaign.check.noFloor")}</p>
                  )
                }
              >
                <div className={styles.single}>
                  {numberInput("min_followers", "min_followers", undefined, trans("campaign.check.followersPlaceholder"))}
                </div>
              </UnderstoodRow>
            </ul>
          </CardContent>
        </Card>

        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>{trans("campaign.check.prefsTitle")}</CardTitle>
            <CardDescription>{trans("campaign.check.prefsBody")}</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className={styles.rows}>
              <UnderstoodRow field="categories" campaign={campaign}>
                {chips(
                  "preferred_categories",
                  categoryOptions.map((category) => category.value),
                  categoryLabel,
                )}
                {(campaign.category_readings ?? []).map((reading) => (
                  <p key={reading.term_id} className={common.hint}>
                    {trans("campaign.check.readAs", {
                      words: reading.words.join(" "),
                      name: reading.name,
                    })}
                  </p>
                ))}
                {values.preferred_categories
                  .filter((value) => categoryChoices(value).length)
                  .map((value) => (
                    <p key={value} className={common.hint}>
                      {trans("campaign.check.chooseOne", { value })}{" "}
                      {categoryChoices(value).map(categoryLabel).join(", ")}
                    </p>
                  ))}
                {toTaxonomyIds(campaign.requirements.preferred_categories ?? []).updated ? (
                  <p className={common.hint}>{trans("campaign.check.categoriesUpdated")}</p>
                ) : null}
              </UnderstoodRow>

              <UnderstoodRow field="rules" campaign={campaign} htmlFor="new-rule">
                <div className={common.stackTight}>
                  {values.mandatory_constraints.length ? (
                    <ul className={styles.ruleList}>
                      {values.mandatory_constraints.map((rule, index) => (
                        <li key={`${rule}-${index}`} className={styles.rule}>
                          <span className={styles.ruleText}>{rule}</span>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            aria-label={trans("campaign.check.removeRule", { rule })}
                            onClick={() =>
                              form.setValue(
                                "mandatory_constraints",
                                values.mandatory_constraints.filter((_, at) => at !== index),
                                { shouldDirty: true },
                              )
                            }
                          >
                            <X />
                          </Button>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  <div className={styles.addRule}>
                    <Input
                      id="new-rule"
                      value={newRule}
                      onChange={(event) => setNewRule(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                          addRule();
                        }
                      }}
                      placeholder={trans("campaign.check.rulePlaceholder")}
                    />
                    <Button type="button" variant="outline" onClick={addRule} disabled={!newRule.trim()}>
                      <Plus data-icon="inline-start" />
                      {trans("campaign.check.addRule")}
                    </Button>
                  </div>
                </div>
              </UnderstoodRow>

              <UnderstoodRow field="exclusivity" campaign={campaign} htmlFor="exclusivity_days">
                <div className={styles.exclusivity}>
                  {numberInput("exclusivity_days", "exclusivity_days", trans("campaign.check.days"), trans("campaign.check.noExclusivity"))}
                  <Controller
                    control={form.control}
                    name="exclusivity_scope"
                    render={({ field }) => (
                      <InputGroup>
                        <InputGroupAddon>
                          <InputGroupText>{trans("campaign.check.against")}</InputGroupText>
                        </InputGroupAddon>
                        <InputGroupInput
                          name={field.name}
                          value={field.value}
                          onChange={field.onChange}
                          onBlur={field.onBlur}
                          placeholder={trans("campaign.check.againstPlaceholder")}
                          aria-label={trans("campaign.check.against")}
                        />
                      </InputGroup>
                    )}
                  />
                </div>
              </UnderstoodRow>

              <UnderstoodRow field="objective" campaign={campaign} htmlFor="objective">
                <Controller
                  control={form.control}
                  name="objective"
                  render={({ field }) => (
                    <Select value={field.value} onValueChange={field.onChange}>
                      <SelectTrigger id="objective" className={styles.select}>
                        <SelectValue placeholder={trans("campaign.check.selectObjective")} />
                      </SelectTrigger>
                      <SelectContent>
                        {OBJECTIVES.map((objective) => (
                          <SelectItem key={objective.value} value={objective.value}>
                            {trans(objective.labelKey)}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                />
              </UnderstoodRow>

              <UnderstoodRow field="budget" campaign={campaign} label={trans("campaign.check.totalBudget")} htmlFor="budget_min" required>
                <div className={styles.pair}>
                  {numberInput("budget_min", "budget_min", trans("campaign.check.budgetMin"))}
                  {numberInput("budget_max", "budget_max", trans("campaign.check.budgetMax"))}
                </div>
              </UnderstoodRow>

              <UnderstoodRow
                field="deliverables"
                campaign={campaign}
                required
                badge={
                  tickedDeliverables ? (
                    <Badge className={common.badgeSuccess}>
                      <CircleCheck aria-hidden />
                      {trans("campaign.check.fromYou")}
                    </Badge>
                  ) : undefined
                }
                note={
                  tickedDeliverables ? (
                    <p className={styles.sourceSpan}>{trans("campaign.check.tickedBefore")}</p>
                  ) : undefined
                }
              >
                <Controller
                  control={form.control}
                  name="content_types"
                  render={({ field }) => (
                    <ToggleGroup
                      type="multiple"
                      variant="outline"
                      size="sm"
                      value={field.value}
                      onValueChange={(value) => field.onChange(value as Deliverable[])}
                      className={styles.chips}
                    >
                      {DELIVERABLES.map((item) => (
                        <ToggleGroupItem key={item.value} value={item.value}>
                          <PlatformIcon platform={item.platform} size="sm" />
                          {trans(item.labelKey)}
                        </ToggleGroupItem>
                      ))}
                    </ToggleGroup>
                  )}
                />
              </UnderstoodRow>

              <UnderstoodRow
                campaign={campaign}
                label={trans("campaign.check.discoverable")}
                badge={
                  <Badge variant="outline">
                    {values.is_discoverable ? trans("campaign.check.defaultYes") : trans("campaign.check.changedNo")}
                  </Badge>
                }
                note={
                  <p className={styles.sourceSpan}>
                    {values.is_discoverable
                      ? trans("campaign.check.discoverableOn")
                      : trans("campaign.check.discoverableOff")}
                  </p>
                }
              >
                <Controller
                  control={form.control}
                  name="is_discoverable"
                  render={({ field }) => (
                    <ToggleGroup
                      type="single"
                      variant="outline"
                      size="sm"
                      value={field.value ? "yes" : "no"}
                      // A single toggle group allows "nothing picked"; keep the last choice then.
                      onValueChange={(value) => value && field.onChange(value === "yes")}
                      className={styles.chips}
                      aria-label={trans("campaign.check.discoverable")}
                    >
                      <ToggleGroupItem value="yes">{trans("campaign.check.yes")}</ToggleGroupItem>
                      <ToggleGroupItem value="no">{trans("campaign.check.no")}</ToggleGroupItem>
                    </ToggleGroup>
                  )}
                />
              </UnderstoodRow>
            </ul>
          </CardContent>
        </Card>
      </form>

      {matchingOn && terms && <DealTermsCard campaign={campaign} value={terms} onChange={setTerms} />}

      <CompetitorRulesCard rules={rules} onChange={setRules} />

      {missing.length ? (
        <Alert className={styles.summaryCheck}>
          <CircleAlert aria-hidden />
          <AlertDescription>{missing.join(" ")}</AlertDescription>
        </Alert>
      ) : null}

      <SetupFooter
        onBack={() => goToStep(CampaignStep.Describe, campaign.id)}
        backLabel={trans("campaign.check.editBrief")}
        formId="check-form"
        continueLabel={
          matchingOn && save.isLoading ? trans("matching.generating") : trans("campaign.check.confirm")
        }
        disabled={missing.length > 0}
        saving={save.isLoading}
        error={save.error}
        extra={<span className={mergeClassProp(common.hint, styles.stamp)}>{trans("campaign.check.stamp")}</span>}
      />
    </SetupRailColumns>
  );
}

export { CheckBriefPage as Component };
