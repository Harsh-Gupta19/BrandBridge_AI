import { zodResolver } from "@hookform/resolvers/zod";
import { Check, Hourglass, Info, ShieldCheck, Sparkles, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z as zod } from "zod";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldLabel,
  FieldTitle,
} from "@/components/ui/field";
import { Progress } from "@/components/ui/progress";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  categoryLabel,
  CONTENT_FORMATS,
  CUSTOM_FORMAT_MAX,
  languageLabel,
  MAX_CATEGORIES,
  MAX_TOPICS,
  platformName,
} from "@/features/creators/setup/catalog";
import {
  categoryOf,
  toTaxonomyIds,
  useCategoryOptions,
} from "@/features/taxonomy/categories";
import { formatDateTime, toWholePercent } from "@/features/creators/setup/format";
import { contentSuggestion } from "@/features/creators/setup/suggestions";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { useApi } from "@/hooks/useApi";
import { Trans, trans } from "@/i18n";
import {
  type ContentAnalysis,
  ContentAnalysisStatus,
  ContentFormat,
  type CreatorProfile,
  CreatorSetupStep,
  SuggestionDecision,
} from "@/services/Creators/types";
import { creatorService } from "@/services/Creators/creatorService";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import { taxonomyNames } from "@/types/taxonomy";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { ChipInput } from "../ChipInput";
import { CreatorModelSummary } from "./CreatorModelSummary";
import { RailCard, RailFact } from "../RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";
import { ShareBar } from "../ShareBar";

import styles from "./ContentPage.module.scss";

const POLL_MS = 2000;
const SECONDS_PER_POST = 0.3;

function createContentSchema() {
  return zod
    .object({
      categories: zod
        .array(zod.string())
        .min(1, trans("creatorSetup.content.validation.categoriesRequired"))
        .max(
          MAX_CATEGORIES,
          trans("creatorSetup.content.validation.tooManyCategories", { max: MAX_CATEGORIES }),
        ),
      content_topics: zod
        .array(zod.string())
        .max(
          MAX_TOPICS,
          trans("creatorSetup.content.validation.tooManyTopics", { max: MAX_TOPICS }),
        ),
      content_formats: zod.array(zod.nativeEnum(ContentFormat)),
      custom_formats: zod.array(zod.string()),
      suggestion_decision: zod.nativeEnum(SuggestionDecision).nullable(),
    })
    .refine((values) => values.content_formats.length + values.custom_formats.length > 0, {
      path: ["content_formats"],
      message: trans("creatorSetup.content.validation.formatsRequired"),
    });
}

type ContentValues = zod.infer<ReturnType<typeof createContentSchema>>;

const detectedFormats = (analysis: ContentAnalysis) =>
  analysis.detected_formats.filter((entry) => entry.seen > 0).map((entry) => entry.format);

function defaultsFrom(profile: CreatorProfile): ContentValues {
  const analysis = profile.content_analysis;
  return {
    // Older category words are shown, and saved, as the taxonomy term they now mean.
    categories: toTaxonomyIds(profile.categories).ids,
    content_topics: profile.content_topics,
    content_formats:
      profile.content_formats.length || analysis.status !== ContentAnalysisStatus.Ready
        ? profile.content_formats
        : detectedFormats(analysis),
    custom_formats: profile.custom_formats,
    suggestion_decision: analysis.decision,
  };
}

// B04 · Your profile, part 2: categories, topics and formats. While we are still reading the
// posts (B05) the analysis card shows progress and the page fills in when it is ready.
export function ContentPage() {
  const { profile, goToStep, reload } = useCreatorSetup();
  const save = useSaveStep();
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(createContentSchema, []);
  const form = useForm<ContentValues>({
    resolver: zodResolver(schema),
    defaultValues: profile ? defaultsFrom(profile) : undefined,
  });
  const { control, watch, setValue, getValues, formState } = form;

  const analysis = profile?.content_analysis;
  const status = analysis?.status ?? ContentAnalysisStatus.NotAvailable;
  const running = status === ContentAnalysisStatus.Running;
  const modelsEnabled = import.meta.env.VITE_CONTENT_ANALYSIS_ENABLED === "true";

  // Keep reading the analysis while it runs; the layout swaps the profile in place.
  useEffect(() => {
    if (!running || modelsEnabled) return;
    const timer = window.setInterval(() => void reload(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, modelsEnabled, reload]);

  // When it finishes on this page, pre-tick what we saw unless the creator already chose.
  const previousStatus = useRef(status);
  useEffect(() => {
    if (
      previousStatus.current === ContentAnalysisStatus.Running &&
      status === ContentAnalysisStatus.Ready &&
      analysis &&
      !formState.dirtyFields.content_formats &&
      getValues("content_formats").length === 0
    ) {
      setValue("content_formats", detectedFormats(analysis));
    }
    previousStatus.current = status;
  }, [status, analysis, formState.dirtyFields.content_formats, getValues, setValue]);

  const categoryOptions = useCategoryOptions();

  // The Output01 summary (models on) feeds the "Use these" suggestion; the card below reads it too.
  const models = useApi((signal, creatorId: string) => creatorService.getAnalysis(signal, creatorId));
  const loadModels = models.execute;
  const profileId = profile?.id;
  useEffect(() => {
    if (modelsEnabled && profileId) void loadModels(profileId);
  }, [modelsEnabled, profileId, loadModels]);
  const taxonomy = useApi((signal) => taxonomyService.get(signal), { immediate: modelsEnabled });
  const subjectTagNames = useMemo(
    () => taxonomyNames(taxonomy.data).subject_tag ?? {},
    [taxonomy.data],
  );

  if (!profile || !analysis) return null;

  const categories = watch("categories");
  // Each picked value is a category id or one of its subcategory ids.
  const pickedIn = (categoryId: string) =>
    categories.find((value) => categoryOf(value) === categoryId);
  const categoriesUpdated = toTaxonomyIds(profile.categories).updated;
  const decision = watch("suggestion_decision");
  const connected = new Set(profile.social_accounts.map((account) => account.platform));
  const seenByFormat = new Map(
    analysis.detected_formats.map((entry) => [entry.format, entry.seen]),
  );
  // Output01 when its summary is ready, else the older post analysis (v9 B04).
  const suggestion = contentSuggestion(modelsEnabled ? models.data : null, analysis, subjectTagNames);
  const showSuggestion = decision === null && suggestion !== null;

  const applySuggestions = () => {
    if (!suggestion) return;
    const topics = getValues("content_topics");
    const merged = [...topics];
    for (const topic of suggestion.topics) {
      if (
        merged.length < MAX_TOPICS &&
        !merged.some((entry) => entry.toLowerCase() === topic.toLowerCase())
      )
        merged.push(topic);
    }
    const picked = getValues("categories");
    const withCategories = [...picked];
    for (const category of suggestion.categories) {
      const taken = withCategories.some((value) => categoryOf(value) === categoryOf(category));
      if (withCategories.length < MAX_CATEGORIES && !taken) withCategories.push(category);
    }
    setValue("content_topics", merged, { shouldDirty: true });
    setValue("categories", withCategories, {
      shouldDirty: true,
      shouldValidate: formState.isSubmitted,
    });
    setValue("suggestion_decision", SuggestionDecision.Used, { shouldDirty: true });
  };

  const submit = form.handleSubmit(
    (values) =>
      void save.execute({
        setup_step: CreatorSetupStep.Content,
        profile: values,
      }),
    () => focusFirstInvalid(formRef.current),
  );

  const remainingSeconds = Math.max(
    5,
    Math.round((analysis.posts_total - analysis.posts_read) * SECONDS_PER_POST),
  );

  return (
    <div className={styles.root}>
      <SetupColumns
        aside={
          <>
            {running && !modelsEnabled ? (
              <RailCard icon={Hourglass} title={trans("creatorSetup.content.rail.whenTitle")}>
                <p>{trans("creatorSetup.content.rail.whenBanner")}</p>
                <p>{trans("creatorSetup.content.rail.whenChoose")}</p>
              </RailCard>
            ) : (
              <RailCard
                icon={ShieldCheck}
                title={trans("creatorSetup.content.rail.suggestTitle")}
                subtitle={trans("creatorSetup.content.rail.suggestSubtitle")}
              >
                <p>{trans("creatorSetup.content.rail.suggestBody")}</p>
                <RailFact label={trans("creatorSetup.content.rail.basedOnLabel")}>
                  {trans("creatorSetup.content.rail.basedOn", {
                    count: (modelsEnabled && models.data?.summary?.posts.total) || analysis.posts_total,
                  })}
                </RailFact>
                <RailFact label={trans("creatorSetup.content.rail.choiceLabel")}>
                  {trans("creatorSetup.content.rail.choice")}
                </RailFact>
              </RailCard>
            )}
            {modelsEnabled ? (
              <RailCard icon={Info} title={trans("contentInsights.somethingWrongTitle")}>
                <p>
                  <Trans
                    k="contentInsights.somethingWrong"
                    values={{
                      link: (text) => (
                        <Link className={common.link} to={paths.dashboard.profileContent}>
                          {text}
                        </Link>
                      ),
                    }}
                  />
                </p>
              </RailCard>
            ) : null}
          </>
        }
      >
        {modelsEnabled ? (
          <CreatorModelSummary
            creatorId={profile.id}
            legacyAnalysis={analysis}
            accounts={profile.social_accounts}
          />
        ) : status === ContentAnalysisStatus.Running || status === ContentAnalysisStatus.Ready ? (
          <Card className={common.cardRoomy} aria-busy={running || undefined}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("creatorSetup.content.foundTitle")}</CardTitle>
              <CardDescription>
                {running
                  ? trans("creatorSetup.content.runningDescription", {
                      count: analysis.posts_total,
                    })
                  : trans("creatorSetup.content.foundDescription", {
                      count: analysis.posts_total,
                      date: formatDateTime(analysis.analysed_at),
                    })}
              </CardDescription>
              <CardAction>
                {running ? (
                  <Badge className={styles.readingBadge}>
                    <Sparkles className={common.pulse} aria-hidden />
                    {trans("creatorSetup.content.reading")}
                  </Badge>
                ) : (
                  <Badge className={common.badgeSuccess}>
                    <Check aria-hidden />
                    {trans("creatorSetup.content.ready")}
                  </Badge>
                )}
              </CardAction>
            </CardHeader>
            <CardContent className={styles.cardBody}>
              {running ? (
                <div className={styles.readProgress} aria-live="polite">
                  <div className={styles.readProgressLabels}>
                    <span className={styles.readProgressCount}>
                      {trans("creatorSetup.content.readProgress", {
                        read: analysis.posts_read,
                        total: analysis.posts_total,
                      })}
                    </span>
                    <span className={styles.readProgressTime}>
                      {trans("creatorSetup.content.timeLeft", { seconds: remainingSeconds })}
                    </span>
                  </div>
                  <Progress
                    value={(analysis.posts_read / Math.max(analysis.posts_total, 1)) * 100}
                    aria-label={trans("creatorSetup.content.reading")}
                    className={styles.readProgressBar}
                  />
                </div>
              ) : null}
              <div className={styles.findings}>
                <div className={styles.finding}>
                  <p className={common.eyebrow}>
                    {trans("creatorSetup.content.topicsHeading")}
                  </p>
                  {running
                    ? [0, 1, 2].map((row) => <Skeleton key={row} className={styles.skeletonShare} />)
                    : analysis.topics.map((topic) => (
                        <ShareBar key={topic.label} label={topic.label} share={topic.share} />
                      ))}
                  {!running ? (
                    <p className={common.hint}>
                      {trans("creatorSetup.content.topicsNote")}
                    </p>
                  ) : null}
                </div>
                <div className={styles.finding}>
                  <p className={common.eyebrow}>
                    {trans("creatorSetup.content.languagesHeading")}
                  </p>
                  {running
                    ? [0, 1, 2].map((row) => <Skeleton key={row} className={styles.skeletonShare} />)
                    : analysis.languages.map((language) => (
                        <ShareBar
                          key={language.code}
                          label={languageLabel(language.code)}
                          share={language.share}
                        />
                      ))}
                  {!running ? (
                    <p className={common.hint}>
                      {trans("creatorSetup.content.languagesNote")}
                    </p>
                  ) : null}
                </div>
              </div>
            </CardContent>
          </Card>
        ) : null}

        {!modelsEnabled && running ? (
          <Alert className={common.calloutMuted}>
            <Info aria-hidden />
            <AlertTitle>{trans("creatorSetup.content.waitingTitle")}</AlertTitle>
            <AlertDescription>{trans("creatorSetup.content.waitingBody")}</AlertDescription>
          </Alert>
        ) : null}
        {!modelsEnabled && status === ContentAnalysisStatus.Failed ? (
          <Alert>
            <TriangleAlert className={styles.warningIcon} aria-hidden />
            <AlertTitle>{trans("creatorSetup.content.failedTitle")}</AlertTitle>
            <AlertDescription>{trans("creatorSetup.content.failedBody")}</AlertDescription>
          </Alert>
        ) : null}
        {!modelsEnabled && status === ContentAnalysisStatus.NotAvailable ? (
          <Alert className={common.calloutMuted}>
            <Info aria-hidden />
            <AlertTitle>{trans("creatorSetup.content.noAccountTitle")}</AlertTitle>
            <AlertDescription>{trans("creatorSetup.content.noAccountBody")}</AlertDescription>
          </Alert>
        ) : null}
        {showSuggestion ? (
          <Alert className={styles.suggestion}>
            <Sparkles className={styles.suggestionIcon} aria-hidden />
            <AlertDescription className={styles.suggestionText}>
              {suggestion?.source === "models"
                ? trans("creatorSetup.content.suggestionModels", {
                    categories: suggestion.categories.map(categoryLabel).join(", "),
                    topics: suggestion.topics.join(", "),
                  })
                : trans("creatorSetup.content.suggestion", {
                    topics: analysis.topics
                      .map((topic) => `${topic.label.toLowerCase()} (${toWholePercent(topic.share)}%)`)
                      .join(", "),
                  })}
            </AlertDescription>
            <AlertAction className={styles.suggestionActions}>
              <Button size="sm" onClick={applySuggestions}>
                {trans("creatorSetup.content.useThese")}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() =>
                  setValue("suggestion_decision", SuggestionDecision.Ignored, { shouldDirty: true })
                }
              >
                {trans("creatorSetup.content.ignore")}
              </Button>
            </AlertAction>
          </Alert>
        ) : null}
        {decision === SuggestionDecision.Used && formState.dirtyFields.suggestion_decision ? (
          <p role="status" className={styles.suggestionUsed}>
            <Check className={common.icon} aria-hidden />
            {trans("creatorSetup.content.suggestionUsed")}
          </p>
        ) : null}

        <form ref={formRef} id="content-form" onSubmit={submit} noValidate className={common.stackLarge}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("creatorSetup.content.createTitle")}</CardTitle>
              <CardDescription>{trans("creatorSetup.content.createDescription")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.cardBody}>
              <Controller
                control={control}
                name="categories"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    <div className={common.rowWrap}>
                      <FieldTitle id="categories-label">
                        {trans("creatorSetup.content.categories", { max: MAX_CATEGORIES })}
                      </FieldTitle>
                      <Badge variant="secondary">
                        {trans("creatorSetup.content.categoriesUsed", {
                          count: field.value.length,
                          max: MAX_CATEGORIES,
                        })}
                      </Badge>
                      {suggestion?.categories.length ? (
                        <Badge variant="outline" className={styles.suggestedBadge}>
                          <Sparkles aria-hidden />
                          {trans("creatorSetup.content.suggested", {
                            categories: suggestion.categories.map(categoryLabel).join(", "),
                          })}
                        </Badge>
                      ) : null}
                    </div>
                    <ToggleGroup
                      type="multiple"
                      variant="outline"
                      size="sm"
                      spacing={2}
                      value={field.value.map(categoryOf)}
                      onValueChange={(value) =>
                        // Keep a category's chosen subcategory when another pill is toggled.
                        field.onChange(
                          value.slice(0, MAX_CATEGORIES).map((id) => pickedIn(id) ?? id),
                        )
                      }
                      aria-labelledby="categories-label"
                      aria-describedby="categories-hint categories-error"
                      className={styles.categories}
                    >
                      {categoryOptions.map((category) => {
                        const selected = pickedIn(category.value) !== undefined;
                        return (
                          <ToggleGroupItem
                            key={category.value}
                            value={category.value}
                            disabled={!selected && categories.length >= MAX_CATEGORIES}
                            className={styles.category}
                          >
                            {selected ? <Check aria-hidden /> : null}
                            {category.label}
                          </ToggleGroupItem>
                        );
                      })}
                    </ToggleGroup>
                    {categoryOptions
                      .filter((category) => pickedIn(category.value) && category.subcategories.length)
                      .map((category) => {
                        const picked = pickedIn(category.value)!;
                        return (
                          <div key={category.value} className={styles.narrow}>
                            <span className={styles.narrowLabel} id={`narrow-${category.value}`}>
                              {trans("creatorSetup.content.narrow", { category: category.label })}
                            </span>
                            <ToggleGroup
                              type="single"
                              variant="outline"
                              size="sm"
                              spacing={2}
                              value={picked === category.value ? "" : picked}
                              onValueChange={(sub) =>
                                field.onChange(
                                  field.value.map((value) =>
                                    value === picked ? sub || category.value : value,
                                  ),
                                )
                              }
                              aria-labelledby={`narrow-${category.value}`}
                              className={styles.categories}
                            >
                              {category.subcategories.map((sub) => (
                                <ToggleGroupItem
                                  key={sub.value}
                                  value={sub.value}
                                  className={styles.subcategory}
                                >
                                  {sub.label}
                                </ToggleGroupItem>
                              ))}
                            </ToggleGroup>
                          </div>
                        );
                      })}
                    {categoriesUpdated ? (
                      <p className={common.hint}>{trans("creatorSetup.content.categoriesUpdated")}</p>
                    ) : null}
                    <FieldDescription id="categories-hint">
                      {trans("creatorSetup.content.categoriesHint")}
                    </FieldDescription>
                    <FormError id="categories-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />

              {status === ContentAnalysisStatus.Ready && analysis.low_content_categories.length ? (
                <>
                  <Separator />
                  <div className={common.stackSmall}>
                    <p className={styles.littleTitle}>
                      {trans("creatorSetup.content.littleTitle")}
                    </p>
                    <div className={styles.littleList}>
                      {analysis.low_content_categories.map((entry) => (
                        <Badge
                          key={entry.category}
                          variant="outline"
                          className={styles.littleCategory}
                        >
                          {categoryLabel(entry.category)}
                          <span className={common.numeric}>{toWholePercent(entry.share)}%</span>
                        </Badge>
                      ))}
                    </div>
                    <p className={common.hint}>
                      {trans("creatorSetup.content.littleHint")}
                    </p>
                  </div>
                </>
              ) : running ? (
                <>
                  <Separator />
                  <div className={common.stackSmall}>
                    <p className={styles.littleTitle}>
                      {trans("creatorSetup.content.littleTitle")}
                    </p>
                    <div className={styles.littleList}>
                      {[0, 1, 2, 3].map((chip) => (
                        <Skeleton key={chip} className={styles.skeletonChip} />
                      ))}
                    </div>
                  </div>
                </>
              ) : null}

              <Separator />
              <Controller
                control={control}
                name="content_topics"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    <FieldLabel htmlFor="topics">{trans("creatorSetup.content.topics")}</FieldLabel>
                    <ChipInput
                      id="topics"
                      values={field.value}
                      onChange={field.onChange}
                      max={MAX_TOPICS}
                      label={trans("creatorSetup.content.topics")}
                      placeholder={trans("creatorSetup.content.topicPlaceholder")}
                      describedBy="topics-hint"
                    />
                    <FieldDescription id="topics-hint">
                      {trans("creatorSetup.content.topicsHint", { max: MAX_TOPICS })}
                    </FieldDescription>
                    <FormError id="topics-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("creatorSetup.content.formatsTitle")}
              </CardTitle>
              <CardDescription>
                {running
                  ? trans("creatorSetup.content.formatsDescriptionRunning")
                  : trans("creatorSetup.content.formatsDescription")}
              </CardDescription>
            </CardHeader>
            <CardContent className={styles.cardBody}>
              <Controller
                control={control}
                name="content_formats"
                render={({ field, fieldState }) => (
                  <div className={common.stackSmall}>
                    <div
                      role="group"
                      aria-label={trans("creatorSetup.content.formatsTitle")}
                      className={styles.formats}
                    >
                      {CONTENT_FORMATS.map((info) => {
                        const available = connected.has(info.platform);
                        const seen = seenByFormat.get(info.format) ?? 0;
                        const checked = field.value.includes(info.format);
                        const id = `format-${info.format}`;
                        return (
                          <FieldLabel
                            key={info.format}
                            htmlFor={id}
                            className={mergeClassProp(!available && styles.formatUnavailable)}
                          >
                            <Field orientation="horizontal" data-disabled={!available || undefined}>
                              <Checkbox
                                id={id}
                                checked={checked}
                                disabled={!available}
                                aria-invalid={fieldState.invalid || undefined}
                                onCheckedChange={(next) =>
                                  field.onChange(
                                    next
                                      ? [...field.value, info.format]
                                      : field.value.filter((format) => format !== info.format),
                                  )
                                }
                              />
                              <FieldContent>
                                <FieldTitle>
                                  <PlatformIcon platform={info.platform} size="sm" />
                                  {trans(info.labelKey)}
                                </FieldTitle>
                                <FieldDescription className={styles.formatHint}>
                                  {trans(info.hintKey)}
                                </FieldDescription>
                                <span
                                  className={mergeClassProp(
                                    styles.formatSeen,
                                    seen && styles.formatSeenInPosts,
                                  )}
                                >
                                  {!available
                                    ? trans("creatorSetup.content.connectFirst", {
                                        platform: platformName(info.platform),
                                      })
                                    : running
                                      ? null
                                      : seen
                                        ? trans("creatorSetup.content.seenIn", {
                                            seen,
                                            total: analysis.posts_total,
                                          })
                                        : trans("creatorSetup.content.notSeen")}
                                </span>
                                {running && available ? <Skeleton className={styles.skeletonSeen} /> : null}
                              </FieldContent>
                            </Field>
                          </FieldLabel>
                        );
                      })}
                    </div>
                    <FormError id="formats-error" message={fieldState.error?.message} />
                  </div>
                )}
              />

              <Separator />
              <Controller
                control={control}
                name="custom_formats"
                render={({ field }) => (
                  <Field>
                    <FieldLabel htmlFor="custom-formats">
                      {trans("creatorSetup.content.ownFormats")}
                    </FieldLabel>
                    <FieldDescription id="custom-formats-hint">
                      {trans("creatorSetup.content.ownFormatsHint")}
                    </FieldDescription>
                    <ChipInput
                      id="custom-formats"
                      values={field.value}
                      onChange={field.onChange}
                      maxLength={CUSTOM_FORMAT_MAX}
                      max={6}
                      label={trans("creatorSetup.content.ownFormats")}
                      placeholder={trans("creatorSetup.content.ownFormatPlaceholder")}
                      describedBy="custom-formats-hint"
                    />
                  </Field>
                )}
              />

              <p className={styles.priceNote}>
                <Info className={common.iconSmall} aria-hidden />
                {trans("creatorSetup.content.priceNote")}
              </p>
            </CardContent>
          </Card>
        </form>

        <SetupFooter
          onBack={() => goToStep(CreatorSetupStep.Basics)}
          formId="content-form"
          saving={save.isLoading}
          error={save.error}
        />
      </SetupColumns>
    </div>
  );
}

export { ContentPage as Component };
