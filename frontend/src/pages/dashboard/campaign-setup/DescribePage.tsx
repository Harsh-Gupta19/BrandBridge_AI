import { zodResolver } from "@hookform/resolvers/zod";
import { Check, LifeBuoy, ListChecks, ScanText, WandSparkles } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { z as zod } from "zod";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { PlatformIcon } from "@/components/PlatformIcon";
import { SetupRailColumns } from "@/components/setup/SetupRailColumns";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  BRIEF_MAX,
  CAMPAIGN_PLATFORMS,
  DELIVERABLES,
  MIN_BRIEF_WORDS,
  exampleBrief,
  wordCount,
} from "@/features/campaigns/campaignFlow";
import { peekImportedBrief, takeImportedBrief } from "@/features/campaigns/campaignDisplay";
import { useCampaignFlow, useSaveCampaign } from "@/features/campaigns/useCampaignFlow";
import { platformName } from "@/features/creators/setup/catalog";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { BrandProductStatus } from "@/services/Brands/types";
import { CampaignStep, type CampaignDescribe, Deliverable } from "@/services/Campaigns/types";
import { Platform } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";


import styles from "./DescribePage.module.scss";

const NO_PRODUCT = "none";

function createDescribeSchema(forReading: boolean) {
  return zod.object({
    title: zod
      .string()
      .trim()
      .min(1, trans("campaign.describe.validation.nameRequired"))
      .max(120, trans("campaign.describe.validation.nameTooLong")),
    product_id: zod.string(),
    raw_brief: zod
      .string()
      .max(BRIEF_MAX)
      .refine((value) => value.trim().length > 0, {
        message: trans("campaign.describe.validation.briefRequired"),
      })
      .refine((value) => !forReading || wordCount(value) >= MIN_BRIEF_WORDS, {
        message: trans("campaign.describe.tooShort", { min: MIN_BRIEF_WORDS }),
      }),
    preferred_platforms: zod.array(zod.nativeEnum(Platform)),
    content_formats: zod.array(zod.nativeEnum(Deliverable)),
  });
}

type DescribeValues = zod.infer<ReturnType<typeof createDescribeSchema>>;

const toDescribe = (values: DescribeValues): CampaignDescribe => ({
  title: values.title.trim(),
  product_id: values.product_id === NO_PRODUCT ? null : values.product_id || null,
  raw_brief: values.raw_brief.trim(),
  preferred_platforms: values.preferred_platforms,
  content_formats: values.content_formats,
});

// D07 · Describe. One box instead of a long form: name, product and the brief in plain words.
// "Read my brief" saves and runs extraction (→ D08); "Save draft" just saves.
export function DescribePage() {
  const { campaign, brand, isFirst, goToStep } = useCampaignFlow();
  const { navigateTo } = useAppNavigate();
  const formRef = useRef<HTMLFormElement>(null);
  const products = brand.products.filter((p) => p.status === BrandProductStatus.Active);

  const read = useSaveCampaign((saved) => goToStep(CampaignStep.CheckBrief, saved.id));
  const draft = useSaveCampaign((saved) => {
    toast.success(trans("campaign.describe.draftSaved"));
    if (!campaign) navigateTo(paths.dashboard.newCampaign.describe(saved.id), { replace: true });
  });

  // A brief imported on D06 ("Import brief") starts a new campaign; it's read once.
  const [imported] = useState(() => (campaign ? null : peekImportedBrief()));
  useEffect(() => {
    if (imported) takeImportedBrief();
  }, [imported]);

  const readSchema = useMemo(() => createDescribeSchema(true), []);
  const draftSchema = useMemo(() => createDescribeSchema(false), []);
  const form = useForm<DescribeValues>({
    resolver: zodResolver(readSchema),
    defaultValues: {
      title: campaign?.title ?? "",
      product_id: campaign?.product_id ?? (products.length === 1 ? products[0].id : ""),
      raw_brief: campaign?.raw_brief ?? imported ?? "",
      preferred_platforms: campaign?.preferred_platforms ?? [],
      content_formats: campaign?.content_formats ?? [],
    },
  });
  const brief = form.watch("raw_brief");
  const productId = form.watch("product_id");
  const example = exampleBrief(
    products.find((product) => product.id === productId)?.name ?? null,
    brand.city,
  );
  const words = wordCount(brief);
  const busy = read.isLoading || draft.isLoading;

  // The read takes about five seconds; fill the bar over that time, short of the end.
  const [readPercent, setReadPercent] = useState(0);
  useEffect(() => {
    if (!read.isLoading) {
      setReadPercent(0);
      return;
    }
    const started = Date.now();
    const timer = window.setInterval(
      () => setReadPercent(Math.min(92, Math.round(((Date.now() - started) / 5000) * 92))),
      150,
    );
    return () => window.clearInterval(timer);
  }, [read.isLoading]);

  const submit = form.handleSubmit(
    (values) =>
      void read.execute({
        step: CampaignStep.Describe,
        describe: toDescribe(values),
        read_brief: true,
      }),
    () => focusFirstInvalid(formRef.current),
  );

  const saveDraft = () => {
    const values = form.getValues();
    const parsed = draftSchema.safeParse(values);
    if (!parsed.success) {
      for (const issue of parsed.error.issues) {
        form.setError(issue.path[0] as keyof DescribeValues, { message: issue.message });
      }
      focusFirstInvalid(formRef.current);
      return;
    }
    void draft.execute({ step: CampaignStep.Describe, describe: toDescribe(values), read_brief: false });
  };

  const cancelTo = isFirst ? paths.dashboard.brandSetup.complete : paths.dashboard.campaigns;

  return (
    <SetupRailColumns
      rail={
        <>
          <Card size="sm">
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("campaign.describe.nextTitle")}</CardTitle>
            </CardHeader>
            <CardContent>
              <ol className={styles.nextSteps}>
                {(["read", "confirm", "match"] as const).map((key, index) => (
                  <li key={key} className={styles.nextStep}>
                    <span className={mergeClassProp(styles.nextNumber, index === 0 && styles.nextNumberCurrent)}>
                      {index + 1}
                    </span>
                    <span className={common.textColumn}>
                      <span className={styles.nextStepTitle}>{trans(`campaign.describe.next.${key}.title`)}</span>
                      <span className={common.hint}>{trans(`campaign.describe.next.${key}.body`)}</span>
                    </span>
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>
          <Alert className={common.calloutMuted}>
            <LifeBuoy aria-hidden />
            <AlertTitle>{trans("campaign.describe.fallbackTitle")}</AlertTitle>
            <AlertDescription>{trans("campaign.describe.fallbackBody")}</AlertDescription>
          </Alert>
          <Card size="sm">
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ListChecks className={common.iconMuted} aria-hidden />
                {trans("campaign.describe.goodBriefTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <ul className={styles.goodBrief}>
                {(["where", "maxFee", "dates", "never"] as const).map((key) => (
                  <li key={key} className={styles.goodBriefItem}>
                    <Check className={styles.goodBriefIcon} aria-hidden />
                    {trans(`campaign.describe.goodBrief.${key}`)}
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </>
      }
    >
      <form ref={formRef} id="describe-form" onSubmit={submit} noValidate className={common.stackLarge}>
        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>{trans("campaign.describe.describeTitle")}</CardTitle>
            <CardDescription>{trans("campaign.describe.describeBody")}</CardDescription>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <div className={styles.twoColumns}>
                <Controller
                  control={form.control}
                  name="title"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <FieldLabel htmlFor="title">
                        {trans("campaign.describe.name")}
                        <RequiredMark />
                      </FieldLabel>
                      <Input
                        id="title"
                        name={field.name}
                        value={field.value}
                        onChange={field.onChange}
                        onBlur={field.onBlur}
                        placeholder={trans("campaign.describe.namePlaceholder", {
                          product:
                            products.find((product) => product.id === productId)?.name ??
                            trans("campaign.describe.exampleProduct"),
                        })}
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="title-error"
                      />
                      <FormError id="title-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
                <Controller
                  control={form.control}
                  name="product_id"
                  render={({ field }) => (
                    <Field>
                      <FieldLabel htmlFor="product">{trans("campaign.describe.product")}</FieldLabel>
                      <Select value={field.value} onValueChange={field.onChange}>
                        <SelectTrigger id="product" className={common.fullWidth}>
                          <SelectValue placeholder={trans("campaign.describe.selectProduct")} />
                        </SelectTrigger>
                        <SelectContent>
                          {products.map((product) => (
                            <SelectItem key={product.id} value={product.id}>
                              {product.name}
                            </SelectItem>
                          ))}
                          <SelectItem value={NO_PRODUCT}>{trans("campaign.describe.noProduct")}</SelectItem>
                        </SelectContent>
                      </Select>
                      {field.value === NO_PRODUCT ? (
                        <FieldDescription>{trans("campaign.describe.noProductHint")}</FieldDescription>
                      ) : field.value ? (
                        <FieldDescription>{trans("campaign.describe.productHint")}</FieldDescription>
                      ) : null}
                      {!products.length ? (
                        <FieldDescription>
                          {trans("campaign.describe.noProducts")}{" "}
                          <Link to={paths.dashboard.brandSetup.products} className={common.link}>
                            {trans("campaign.describe.addProducts")}
                          </Link>
                        </FieldDescription>
                      ) : null}
                    </Field>
                  )}
                />
              </div>

              <Controller
                control={form.control}
                name="raw_brief"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    <FieldLabel htmlFor="raw_brief">
                      {trans("campaign.describe.brief")}
                      <RequiredMark />
                    </FieldLabel>
                    <Textarea
                      id="raw_brief"
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      rows={8}
                      maxLength={BRIEF_MAX}
                      autoFocus={!campaign}
                      className={styles.brief}
                      placeholder={trans("campaign.describe.briefPlaceholder", { example })}
                      aria-invalid={fieldState.invalid || undefined}
                      aria-describedby="brief-hint brief-error"
                    />
                    <div className={common.rowBetween}>
                      <FieldDescription id="brief-hint">{trans("campaign.describe.briefHint")}</FieldDescription>
                      <span
                        className={mergeClassProp(
                          common.hint,
                          common.numeric,
                          words >= MIN_BRIEF_WORDS && styles.enoughWords,
                        )}
                      >
                        {trans("campaign.describe.words", { count: words })}
                      </span>
                    </div>
                    <FormError id="brief-error" message={fieldState.error?.message} />
                    {!field.value.trim() ? (
                      <Button
                        type="button"
                        variant="link"
                        size="sm"
                        className={styles.useExample}
                        onClick={() => form.setValue("raw_brief", example, { shouldDirty: true })}
                      >
                        <WandSparkles data-icon="inline-start" />
                        {trans("campaign.describe.useExample")}
                      </Button>
                    ) : null}
                  </Field>
                )}
              />
            </FieldGroup>
          </CardContent>
        </Card>

        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>{trans("campaign.describe.optionalTitle")}</CardTitle>
            <CardDescription>{trans("campaign.describe.optionalBody")}</CardDescription>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <Controller
                control={form.control}
                name="preferred_platforms"
                render={({ field }) => (
                  <Field>
                    <FieldLabel>{trans("campaign.describe.platforms")}</FieldLabel>
                    <ToggleGroup
                      type="multiple"
                      variant="outline"
                      value={field.value}
                      onValueChange={(value) => field.onChange(value as Platform[])}
                      className={styles.platforms}
                    >
                      {CAMPAIGN_PLATFORMS.map((platform) => (
                        <ToggleGroupItem key={platform} value={platform}>
                          <PlatformIcon platform={platform} size="sm" />
                          {platformName(platform)}
                        </ToggleGroupItem>
                      ))}
                    </ToggleGroup>
                  </Field>
                )}
              />

              <Controller
                control={form.control}
                name="content_formats"
                render={({ field }) => (
                  <Field>
                    <FieldLabel>{trans("campaign.describe.deliverables")}</FieldLabel>
                    <div className={styles.deliverables}>
                      {DELIVERABLES.map((item) => {
                        const id = `deliverable-${item.value}`;
                        const checked = field.value.includes(item.value);
                        return (
                          <label key={item.value} htmlFor={id} className={styles.deliverable}>
                            <Checkbox
                              id={id}
                              checked={checked}
                              onCheckedChange={(next) =>
                                field.onChange(
                                  next
                                    ? [...field.value, item.value]
                                    : field.value.filter((value) => value !== item.value),
                                )
                              }
                            />
                            <PlatformIcon platform={item.platform} size="sm" />
                            {trans(item.labelKey)}
                          </label>
                        );
                      })}
                    </div>
                    <FieldDescription>{trans("campaign.describe.deliverablesHint")}</FieldDescription>
                  </Field>
                )}
              />
            </FieldGroup>
          </CardContent>
        </Card>
      </form>

      {read.isLoading ? (
        <Card size="sm" className={styles.reading} aria-live="polite">
          <CardHeader>
            <CardTitle className={common.cardTitleWithIcon}>
              <ScanText className={styles.readingIcon} aria-hidden />
              {trans("campaign.describe.reading")}
            </CardTitle>
          </CardHeader>
          <CardContent className={common.stackTight}>
            <Progress value={readPercent} className={styles.readingBar} aria-label={trans("campaign.describe.reading")} />
            <p className={common.hint}>{trans("campaign.describe.readingHint")}</p>
          </CardContent>
        </Card>
      ) : null}

      <SetupFooter
        onBack={() => navigateTo(cancelTo)}
        backLabel={trans("brandSetup.actions.cancel")}
        formId="describe-form"
        continueLabel={trans("campaign.describe.readBrief")}
        saving={read.isLoading}
        disabled={busy}
        error={read.error ?? draft.error}
        extra={
          <>
            <span className={mergeClassProp(common.hint, styles.takes)}>{trans("campaign.describe.takes")}</span>
            <Button type="button" variant="outline" size="lg" onClick={saveDraft} disabled={busy}>
              {draft.isLoading ? <Spinner /> : null}
              {draft.isLoading ? trans("brandSetup.actions.savingDraft") : trans("brandSetup.actions.saveDraft")}
            </Button>
          </>
        }
      />
    </SetupRailColumns>
  );
}

export { DescribePage as Component };
