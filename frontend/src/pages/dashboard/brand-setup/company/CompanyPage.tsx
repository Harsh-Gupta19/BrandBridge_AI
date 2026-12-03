import { zodResolver } from "@hookform/resolvers/zod";
import { CircleHelp, Globe, ImagePlus, MapPin, Plug, TriangleAlert } from "lucide-react";
import { type ChangeEvent, useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z as zod } from "zod";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { PlatformIcon } from "@/components/PlatformIcon";
import { RailCard, RailFact } from "@/pages/dashboard/creator-setup/RailCard";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { SourceBadge } from "@/pages/dashboard/creator-setup/SourceBadge";
import { BrandAccountStatusBadge } from "../accounts/BrandAccountRow";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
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
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { GSTIN_PATTERN } from "@/features/brands/setup/brandSetupFlow";
import {
  BRAND_DESCRIPTION_MAX,
  BRAND_PLATFORMS,
  INDUSTRIES,
  LOGO_MIN_PX,
  MAX_LOGO_BYTES,
  PAYMENT_TERMS,
} from "@/features/brands/setup/catalog";
import { saveBrand, useBrandSetup, useSaveBrandStep } from "@/features/brands/setup/useBrandSetup";
import {
  audienceText,
  CITIES,
  COUNTRIES,
  platformName,
} from "@/features/creators/setup/catalog";
import { initials } from "@/features/creators/setup/format";
import {
  categoryChoices,
  categoryOf,
  categoryName,
  isLegacyCategory,
  toTaxonomyIds,
  useCategoryOptions,
} from "@/features/taxonomy/categories";
import { useAutosave } from "@/hooks/useAutosave";
import { trans } from "@/i18n";
import {
  type BrandFieldSource,
  type BrandProfile,
  type BrandProfileFields,
  BrandSetupStep,
} from "@/services/Brands/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { BrandSetupColumns } from "../BrandSetupColumns";
import { OtherValueDialog } from "../OtherValueDialog";

import styles from "./CompanyPage.module.scss";

const WEBSITE = /^(https?:\/\/)?([a-z0-9-]+\.)+[a-z]{2,}(\/\S*)?$/i;

const OTHER_INDUSTRY = "other";

/** The creator's SourceBadge says "From Instagram"; a field the brand typed ("BRAND") gets none. */
const fromAccount = (source?: BrandFieldSource) => (source === "BRAND" ? undefined : source);

function createCompanySchema() {
  return zod
    .object({
    logo_uri: zod.string().nullable(),
    brand_name: zod
      .string()
      .trim()
      .min(1, trans("brandSetup.company.validation.nameRequired"))
      .max(120, trans("brandSetup.company.validation.nameTooLong")),
    industry: zod.string().min(1, trans("brandSetup.company.validation.industryRequired")),
    industry_other: zod.string().trim().max(120),
    vertical: zod.string(),
    website_url: zod
      .string()
      .trim()
      .refine((value) => !value || WEBSITE.test(value), {
        message: trans("brandSetup.company.validation.websiteInvalid"),
      }),
    description: zod
      .string()
      .trim()
      .max(
        BRAND_DESCRIPTION_MAX,
        trans("brandSetup.company.validation.descriptionTooLong", { max: BRAND_DESCRIPTION_MAX }),
      ),
    country_code: zod.string().length(2),
    city: zod.string().min(1, trans("brandSetup.company.validation.cityRequired")),
    contact_name: zod
      .string()
      .trim()
      .min(1, trans("brandSetup.company.validation.contactNameRequired"))
      .max(160),
    contact_email: zod
      .string()
      .trim()
      .min(1, trans("brandSetup.company.validation.contactEmailRequired"))
      .refine((value) => !value || zod.string().email().safeParse(value).success, {
        message: trans("brandSetup.company.validation.emailInvalid"),
      }),
    gstin: zod
      .string()
      .trim()
      .transform((value) => value.toUpperCase())
      .refine((value) => !value || GSTIN_PATTERN.test(value), {
        message: trans("brandSetup.company.validation.gstinInvalid"),
      }),
    default_payment_terms_days: zod.number().int().min(0).max(120),
    })
    // "Other" industry: the brand names it.
    .refine((values) => values.industry !== OTHER_INDUSTRY || values.industry_other.length > 0, {
      path: ["industry_other"],
      message: trans("brandSetup.company.validation.industryOtherRequired"),
    });
}

type CompanyValues = zod.input<ReturnType<typeof createCompanySchema>>;

function defaultsFrom(profile: BrandProfile): CompanyValues {
  const country = profile.country_code || "IN";
  return {
    logo_uri: profile.logo_uri,
    brand_name: profile.brand_name,
    // An industry outside the list was typed under "Other".
    industry:
      profile.industry && !INDUSTRIES.some((entry) => entry.value === profile.industry)
        ? OTHER_INDUSTRY
        : (profile.industry ?? ""),
    industry_other:
      profile.industry && !INDUSTRIES.some((entry) => entry.value === profile.industry)
        ? profile.industry
        : "",
    // An older word is shown as the category it now means; a too-broad one has to be re-picked.
    vertical: categoryChoices(profile.vertical ?? "").length
      ? ""
      : categoryOf(toTaxonomyIds(profile.vertical ? [profile.vertical] : []).ids[0] ?? ""),
    website_url: profile.website_url ?? "",
    description: profile.description ?? "",
    country_code: country,
    city: profile.city && CITIES[country]?.includes(profile.city) ? profile.city : "",
    contact_name: profile.contact_name ?? "",
    contact_email: profile.contact_email ?? "",
    gstin: profile.gstin ?? "",
    default_payment_terms_days: profile.default_payment_terms_days,
  };
}

/** Form values → the columns sent; empty text becomes null. */
function toFields(values: CompanyValues): BrandProfileFields {
  const orNull = (value: string) => value.trim() || null;
  return {
    logo_uri: values.logo_uri,
    brand_name: values.brand_name.trim(),
    industry:
      values.industry === OTHER_INDUSTRY
        ? orNull(values.industry_other) ?? OTHER_INDUSTRY
        : orNull(values.industry),
    ...(values.vertical ? { vertical: values.vertical } : {}),
    website_url: orNull(values.website_url),
    description: orNull(values.description),
    country_code: values.country_code,
    city: orNull(values.city),
    contact_name: orNull(values.contact_name),
    contact_email: orNull(values.contact_email),
    gstin: orNull(values.gstin.toUpperCase()),
    default_payment_terms_days: values.default_payment_terms_days,
  };
}

/** Reads an image file and checks it is big enough for a logo. */
function readLogo(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    if (file.size > MAX_LOGO_BYTES) {
      reject(new Error(trans("brandSetup.company.logoTooLarge")));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result);
      const image = new Image();
      image.onload = () =>
        image.naturalWidth < LOGO_MIN_PX || image.naturalHeight < LOGO_MIN_PX
          ? reject(new Error(trans("brandSetup.company.logoTooSmall")))
          : resolve(url);
      image.onerror = () => resolve(url);
      image.src = url;
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

// D03 · Company. Check what the accounts filled in, add industry, city, contact and billing.
// Fields save as you type (draft); "Save and continue" completes the step.
export function CompanyPage() {
  const { profile, setProfile, goToStep } = useBrandSetup();
  const save = useSaveBrandStep();
  const formRef = useRef<HTMLFormElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [logoError, setLogoError] = useState<string>();
  // "Other" in the industry list opens a dialog to name it.
  const [industryDialog, setIndustryDialog] = useState(false);
  const schema = useMemo(createCompanySchema, []);

  const form = useForm<CompanyValues>({
    resolver: zodResolver(schema),
    defaultValues: profile ? defaultsFrom(profile) : undefined,
  });
  const { control, formState, watch, setValue } = form;
  const values = watch();
  const categoryOptions = useCategoryOptions();
  const dirty = formState.dirtyFields;

  // Save as you type: send only the fields that are valid right now, as a draft.
  const autosave = useAutosave(
    values,
    async (current) => {
      if (!profile) return false;
      const parsed = schema.safeParse(current);
      const bad = new Set(
        parsed.success
          ? []
          : parsed.error.issues.map((issue) =>
              issue.path[0] === "industry_other" ? "industry" : issue.path[0],
            ),
      );
      const fields = Object.fromEntries(
        Object.entries(toFields(current)).filter(([key]) => !bad.has(key)),
      ) as BrandProfileFields;
      const { data } = await saveBrand(new AbortController().signal, profile, {
        setup_step: BrandSetupStep.Company,
        draft: true,
        profile: fields,
      });
      setProfile(data);
      return true;
    },
    { enabled: formState.isDirty && !save.isLoading },
  );

  if (!profile) return null;

  const firstAccount = profile.social_accounts[0];
  const country = values.country_code;
  const description = values.description ?? "";
  const websiteUnverified = Boolean(values.website_url) && !profile.website_verified_at;

  const onLogo = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    try {
      setValue("logo_uri", await readLogo(file), { shouldDirty: true });
      setLogoError(undefined);
    } catch (error) {
      setLogoError((error as Error).message);
    }
  };

  const submit = form.handleSubmit(
    (current) =>
      void save.execute({ setup_step: BrandSetupStep.Company, profile: toFields(current) }),
    () => focusFirstInvalid(formRef.current),
  );

  const label = (
    htmlFor: string,
    text: string,
    field?: keyof typeof profile.field_sources,
    required = false,
  ) => (
    <div className={common.rowBetween}>
      <FieldLabel htmlFor={htmlFor}>
        {text}
        {required ? <RequiredMark /> : null}
      </FieldLabel>
      {field ? (
        <SourceBadge
          source={fromAccount(profile.field_sources[field])}
          edited={Boolean(dirty[field as keyof CompanyValues])}
        />
      ) : null}
    </div>
  );

  return (
    <BrandSetupColumns
      aside={
        <RailCard icon={CircleHelp} title={trans("brandSetup.company.rail.title")}>
          <RailFact label={trans("brandSetup.company.rail.gstinLabel")}>
            {trans("brandSetup.company.rail.gstin")}
          </RailFact>
          <RailFact label={trans("brandSetup.company.rail.termsLabel")}>
            {trans("brandSetup.company.rail.terms")}
          </RailFact>
          <RailFact label={trans("brandSetup.company.rail.contactLabel")}>
            {trans("brandSetup.company.rail.contact")}
          </RailFact>
        </RailCard>
      }
    >
      <Card size="sm">
        <CardHeader className={styles.accountsHeader}>
          <div className={common.stackTight}>
            <CardTitle className={common.cardTitle}>{trans("brandSetup.company.accountsTitle")}</CardTitle>
            <CardDescription>{trans("brandSetup.company.accountsDescription")}</CardDescription>
          </div>
          <Link
            to={paths.dashboard.brandSetup.accounts}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            {trans("brandSetup.company.manage")}
          </Link>
        </CardHeader>
        <CardContent className={common.stack}>
          {!profile.social_accounts.length ? (
            <Alert className={common.calloutMuted}>
              <Plug aria-hidden />
              <AlertDescription>{trans("brandSetup.company.noAccounts")}</AlertDescription>
            </Alert>
          ) : null}
          <ul className={styles.accounts}>
            {BRAND_PLATFORMS.map((info) => {
              const account = profile.social_accounts.find((a) => a.platform === info.platform);
              return (
                <li key={info.platform} className={styles.account}>
                  <PlatformIcon platform={info.platform} variant="tile" size="sm" />
                  <span className={styles.accountName}>
                    {account ? `@${account.handle}` : platformName(info.platform)}
                  </span>
                  {account ? (
                    <>
                      <span className={mergeClassProp(common.hint, common.numeric)}>
                        {audienceText(info.platform, account.metrics?.followers ?? null)}
                      </span>
                      <BrandAccountStatusBadge account={account} />
                    </>
                  ) : (
                    <Link
                      to={paths.dashboard.brandSetup.connect(info.platform)}
                      className={buttonVariants({ variant: "ghost", size: "sm" })}
                    >
                      {trans("brandSetup.company.connectPlatform", {
                        platform: platformName(info.platform),
                      })}
                    </Link>
                  )}
                </li>
              );
            })}
          </ul>
        </CardContent>
      </Card>

      <form ref={formRef} id="company-form" onSubmit={submit} noValidate className={common.stackLarge}>
        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>{trans("brandSetup.company.detailsTitle")}</CardTitle>
            <CardDescription>
              {firstAccount
                ? trans("brandSetup.company.detailsDescription", { handle: firstAccount.handle })
                : trans("brandSetup.company.detailsDescriptionManual")}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <Controller
                control={control}
                name="logo_uri"
                render={({ field }) => (
                  <div className={styles.logoRow}>
                    <Avatar className={styles.logo}>
                      {field.value ? <AvatarImage src={field.value} alt="" /> : null}
                      <AvatarFallback className={styles.logoFallback}>
                        {initials(values.brand_name)}
                      </AvatarFallback>
                    </Avatar>
                    <div className={common.stackTight}>
                      <div className={common.rowWrap}>
                        <Button type="button" variant="outline" onClick={() => fileRef.current?.click()}>
                          <ImagePlus data-icon="inline-start" />
                          {field.value
                            ? trans("brandSetup.company.replaceLogo")
                            : trans("brandSetup.company.addLogo")}
                        </Button>
                        {field.value ? (
                          <Button type="button" variant="ghost" onClick={() => field.onChange(null)}>
                            {trans("brandSetup.company.removeLogo")}
                          </Button>
                        ) : null}
                        <SourceBadge
                          source={fromAccount(profile.field_sources.logo_uri)}
                          edited={dirty.logo_uri}
                        />
                      </div>
                      <p className={common.hint}>{trans("brandSetup.company.logoHint")}</p>
                      <FormError id="logo-error" message={logoError} />
                    </div>
                    <input
                      ref={fileRef}
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      className={common.srOnly}
                      aria-label={trans("brandSetup.company.logo")}
                      onChange={(event) => void onLogo(event)}
                    />
                  </div>
                )}
              />

              <div className={styles.twoColumns}>
                <Controller
                  control={control}
                  name="brand_name"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      {label("brand_name", trans("brandSetup.company.brandName"), "brand_name", true)}
                      <Input
                        id="brand_name"
                        name={field.name}
                        value={field.value}
                        onChange={field.onChange}
                        onBlur={field.onBlur}
                        autoComplete="organization"
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="brand_name-error"
                      />
                      <FormError id="brand_name-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
                <Controller
                  control={control}
                  name="industry"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      {label("industry", trans("brandSetup.company.industry"), undefined, true)}
                      <Select
                        value={field.value}
                        onValueChange={(value) =>
                          value === OTHER_INDUSTRY ? setIndustryDialog(true) : field.onChange(value)
                        }
                      >
                        <SelectTrigger
                          id="industry"
                          className={common.fullWidth}
                          aria-invalid={fieldState.invalid || undefined}
                          aria-describedby="industry-error"
                        >
                          <SelectValue placeholder={trans("brandSetup.company.selectIndustry")} />
                        </SelectTrigger>
                        <SelectContent>
                          {INDUSTRIES.map((entry) => (
                            <SelectItem key={entry.value} value={entry.value}>
                              {/* "Other" shows what the brand named it. */}
                              {entry.value === OTHER_INDUSTRY && values.industry_other
                                ? values.industry_other
                                : trans(entry.labelKey)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {field.value === OTHER_INDUSTRY ? (
                        <p className={styles.otherNote}>
                          {trans("brandSetup.company.industryOtherNote")}
                          <Button
                            type="button"
                            variant="link"
                            size="sm"
                            className={styles.otherChange}
                            onClick={() => setIndustryDialog(true)}
                          >
                            {trans("brandSetup.otherDialog.change")}
                          </Button>
                        </p>
                      ) : null}
                      <FormError
                        id="industry-error"
                        message={fieldState.error?.message ?? formState.errors.industry_other?.message}
                      />
                      <OtherValueDialog
                        open={industryDialog}
                        id="industry-other"
                        title={trans("brandSetup.company.industryOtherTitle")}
                        description={trans("brandSetup.company.industryOtherDescription")}
                        label={trans("brandSetup.company.industryOther")}
                        placeholder={trans("brandSetup.company.industryOtherPlaceholder")}
                        requiredMessage={trans("brandSetup.company.validation.industryOtherRequired")}
                        maxLength={120}
                        initialValue={values.industry_other}
                        onCancel={() => setIndustryDialog(false)}
                        onSave={(text) => {
                          setValue("industry_other", text, { shouldDirty: true, shouldValidate: true });
                          field.onChange(OTHER_INDUSTRY);
                          setIndustryDialog(false);
                        }}
                      />
                    </Field>
                  )}
                />
              </div>

              <Controller
                control={control}
                name="vertical"
                render={({ field }) => {
                  const stored = profile?.vertical ?? "";
                  // An older word that is too broad now ("entertainment"): show its choices first.
                  // A vertical is a category only (the column holds 32 characters), so a suggested
                  // subcategory is offered as its category.
                  const choices = categoryChoices(stored).map(categoryOf);
                  const options = choices.length
                    ? [
                        ...categoryOptions.filter((entry) => choices.includes(entry.value)),
                        ...categoryOptions.filter((entry) => !choices.includes(entry.value)),
                      ]
                    : categoryOptions;
                  return (
                    <Field>
                      {label("vertical", trans("brandSetup.company.vertical"))}
                      <Select value={field.value} onValueChange={field.onChange}>
                        <SelectTrigger
                          id="vertical"
                          className={common.fullWidth}
                          aria-describedby="vertical-hint"
                        >
                          <SelectValue placeholder={trans("brandSetup.company.selectVertical")} />
                        </SelectTrigger>
                        <SelectContent>
                          {options.map((entry) => (
                            <SelectItem key={entry.value} value={entry.value}>
                              {entry.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FieldDescription id="vertical-hint">
                        {choices.length && !field.value
                          ? trans("brandSetup.company.verticalChoose", { value: stored })
                          : isLegacyCategory(stored) && field.value === toTaxonomyIds([stored]).ids[0]
                            ? `${categoryName(stored)} — ${trans("brandSetup.company.verticalUpdated")}`
                            : trans("brandSetup.company.verticalHint")}
                      </FieldDescription>
                    </Field>
                  );
                }}
              />

              <Controller
                control={control}
                name="website_url"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    {label("website_url", trans("brandSetup.company.website"), "website_url")}
                    <InputGroup>
                      <InputGroupAddon>
                        <InputGroupText>https://</InputGroupText>
                      </InputGroupAddon>
                      <InputGroupInput
                        id="website_url"
                        name={field.name}
                        value={field.value.replace(/^https?:\/\//, "")}
                        onChange={field.onChange}
                        onBlur={field.onBlur}
                        inputMode="url"
                        placeholder={trans("brandSetup.company.websitePlaceholder")}
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="website_url-error"
                      />
                      <InputGroupAddon align="inline-end">
                        <Globe aria-hidden />
                      </InputGroupAddon>
                    </InputGroup>
                    <FormError id="website_url-error" message={fieldState.error?.message} />
                    {!fieldState.invalid && websiteUnverified ? (
                      <p className={styles.warning}>
                        <TriangleAlert className={common.iconSmall} aria-hidden />
                        {trans("brandSetup.company.websiteUnverified")}
                      </p>
                    ) : null}
                  </Field>
                )}
              />

              <Controller
                control={control}
                name="description"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    {label("description", trans("brandSetup.company.description"), "description")}
                    <Textarea
                      id="description"
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      rows={6}
                      placeholder={trans("brandSetup.company.descriptionPlaceholder")}
                      aria-invalid={fieldState.invalid || undefined}
                      aria-describedby="description-hint description-error"
                    />
                    <div className={common.rowBetween}>
                      <FieldDescription id="description-hint">
                        {trans("brandSetup.company.descriptionHint")}
                      </FieldDescription>
                      <span
                        className={mergeClassProp(
                          common.hint,
                          common.numeric,
                          description.length > BRAND_DESCRIPTION_MAX && styles.overLimit,
                        )}
                      >
                        {trans("brandSetup.company.counter", {
                          count: description.length,
                          max: BRAND_DESCRIPTION_MAX,
                        })}
                      </span>
                    </div>
                    <FormError id="description-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />

              <div className={styles.twoColumns}>
                <Controller
                  control={control}
                  name="country_code"
                  render={({ field }) => (
                    <Field>
                      {label("country_code", trans("brandSetup.company.country"), "country_code")}
                      <Select
                        value={field.value}
                        onValueChange={(value) => {
                          field.onChange(value);
                          setValue("city", "", { shouldDirty: true });
                        }}
                      >
                        <SelectTrigger id="country_code" className={common.fullWidth}>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {COUNTRIES.map((entry) => (
                            <SelectItem key={entry.code} value={entry.code}>
                              {trans(entry.labelKey)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </Field>
                  )}
                />
                <Controller
                  control={control}
                  name="city"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      {label("city", trans("brandSetup.company.city"), undefined, true)}
                      <Select value={field.value} onValueChange={field.onChange}>
                        <SelectTrigger
                          id="city"
                          className={mergeClassProp(common.fullWidth, styles.cityTrigger)}
                          aria-invalid={fieldState.invalid || undefined}
                          aria-describedby="city-error"
                        >
                          <MapPin className={styles.selectIcon} aria-hidden />
                          <SelectValue placeholder={trans("brandSetup.company.selectCity")} />
                        </SelectTrigger>
                        <SelectContent>
                          {(CITIES[country] ?? []).map((city) => (
                            <SelectItem key={city} value={city}>
                              {city}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormError id="city-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
              </div>
            </FieldGroup>
          </CardContent>
        </Card>

        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>{trans("brandSetup.company.contactTitle")}</CardTitle>
            <CardDescription>{trans("brandSetup.company.contactDescription")}</CardDescription>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <div className={styles.twoColumns}>
                <Controller
                  control={control}
                  name="contact_name"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <FieldLabel htmlFor="contact_name">
                        {trans("brandSetup.company.contactName")}
                        <RequiredMark />
                      </FieldLabel>
                      <Input
                        id="contact_name"
                        name={field.name}
                        value={field.value}
                        onChange={field.onChange}
                        onBlur={field.onBlur}
                        autoComplete="name"
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="contact_name-error"
                      />
                      <FormError id="contact_name-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
                <Controller
                  control={control}
                  name="contact_email"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <FieldLabel htmlFor="contact_email">
                        {trans("brandSetup.company.contactEmail")}
                        <RequiredMark />
                      </FieldLabel>
                      <Input
                        id="contact_email"
                        type="email"
                        name={field.name}
                        value={field.value}
                        onChange={field.onChange}
                        onBlur={field.onBlur}
                        autoComplete="email"
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="contact_email-error"
                      />
                      <FormError id="contact_email-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
              </div>
              <div className={styles.twoColumns}>
                <Controller
                  control={control}
                  name="gstin"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <FieldLabel htmlFor="gstin">{trans("brandSetup.company.gstin")}</FieldLabel>
                      <Input
                        id="gstin"
                        name={field.name}
                        value={field.value}
                        onChange={(event) => field.onChange(event.target.value.toUpperCase())}
                        onBlur={field.onBlur}
                        maxLength={15}
                        autoComplete="off"
                        className={styles.gstin}
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="gstin-hint gstin-error"
                      />
                      <FieldDescription id="gstin-hint">{trans("brandSetup.company.gstinHint")}</FieldDescription>
                      <FormError id="gstin-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
                <Controller
                  control={control}
                  name="default_payment_terms_days"
                  render={({ field }) => (
                    <Field>
                      <FieldLabel htmlFor="payment_terms">{trans("brandSetup.company.paymentTerms")}</FieldLabel>
                      <Select
                        value={String(field.value)}
                        onValueChange={(value) => field.onChange(Number(value))}
                      >
                        <SelectTrigger id="payment_terms" className={common.fullWidth}>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {PAYMENT_TERMS.map((days) => (
                            <SelectItem key={days} value={String(days)}>
                              {days === 0
                                ? trans("brandSetup.company.paymentTermsOnDelivery")
                                : trans("brandSetup.company.paymentTermsDays", { days })}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </Field>
                  )}
                />
              </div>
            </FieldGroup>
          </CardContent>
        </Card>
      </form>

      <SetupFooter
        onBack={() =>
          goToStep(
            profile.social_accounts.length
              ? BrandSetupStep.WhatWeFound
              : BrandSetupStep.ConnectAccounts,
          )
        }
        formId="company-form"
        saving={save.isLoading}
        error={save.error}
        extra={
          <span className={styles.autosave} aria-live="polite">
            {autosave.saving ? (
              <>
                <Spinner />
                {trans("creatorSetup.actions.saving")}
              </>
            ) : autosave.savedAt ? (
              trans("brandSetup.actions.savedAt", {
                when: autosave.savedAt.toLocaleTimeString("en-GB", {
                  hour: "2-digit",
                  minute: "2-digit",
                }),
              })
            ) : (
              trans("brandSetup.actions.savedAutomatically")
            )}
          </span>
        }
      />
    </BrandSetupColumns>
  );
}

export { CompanyPage as Component };
