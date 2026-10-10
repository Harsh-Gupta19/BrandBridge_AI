import { zodResolver } from "@hookform/resolvers/zod";
import { Camera, CircleHelp, Languages, MapPin, X } from "lucide-react";
import { type ChangeEvent, useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import {
  CITIES,
  COUNTRIES,
  HEADLINE_MAX,
  LANGUAGES,
  languageLabel,
  TRAVEL_SCOPES,
} from "@/features/creators/setup/catalog";
import { initials } from "@/features/creators/setup/format";
import { previousStep } from "@/features/creators/setup/setupFlow";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import { type CreatorProfile, CreatorSetupStep, TravelScope } from "@/services/Creators/types";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";

import { RailCard, RailFact } from "../RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";
import { SourceBadge } from "../SourceBadge";

import styles from "./BasicsPage.module.scss";

const MAX_PHOTO_BYTES = 2 * 1024 * 1024;

function createBasicsSchema() {
  return zod.object({
    profile_image_url: zod.string().nullable(),
    display_name: zod
      .string()
      .trim()
      .min(1, trans("creatorSetup.basics.validation.nameRequired"))
      .min(2, trans("creatorSetup.basics.validation.nameTooShort"))
      .max(80, trans("creatorSetup.basics.validation.nameTooLong")),
    headline: zod
      .string()
      .trim()
      .max(
        HEADLINE_MAX,
        trans("creatorSetup.basics.validation.headlineTooLong", { max: HEADLINE_MAX }),
      ),
    country_code: zod.string().min(1, trans("creatorSetup.basics.validation.countryRequired")),
    city: zod.string().min(1, trans("creatorSetup.basics.validation.cityRequired")),
    travel_scope: zod.nativeEnum(TravelScope),
    languages: zod
      .array(zod.string())
      .min(1, trans("creatorSetup.basics.validation.languagesRequired")),
  });
}

type BasicsValues = zod.infer<ReturnType<typeof createBasicsSchema>>;

function defaultsFrom(profile: CreatorProfile): BasicsValues {
  const country = profile.country_code ?? "IN";
  return {
    profile_image_url: profile.profile_image_url,
    display_name: profile.display_name,
    headline: profile.headline ?? "",
    country_code: country,
    // Only a city from our list can be matched; anything else is asked again.
    city: profile.city && CITIES[country]?.includes(profile.city) ? profile.city : "",
    travel_scope: profile.travel_scope,
    languages: profile.languages,
  };
}

// B03 · Your profile, part 1: name, photo and headline (pre-filled from the account), place and languages.
export function BasicsPage() {
  const { profile, goToStep } = useCreatorSetup();
  const save = useSaveStep();
  const formRef = useRef<HTMLFormElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [photoError, setPhotoError] = useState<string>();
  const schema = useMemo(createBasicsSchema, []);

  const form = useForm<BasicsValues>({
    resolver: zodResolver(schema),
    defaultValues: profile ? defaultsFrom(profile) : undefined,
  });
  const { control, formState, watch, setValue } = form;

  if (!profile) return null;

  const firstAccount = profile.social_accounts[0];
  const country = watch("country_code");
  const languages = watch("languages");
  const headline = watch("headline");
  const dirty = formState.dirtyFields;
  const back = previousStep(CreatorSetupStep.Basics, profile);

  const onPhoto = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > MAX_PHOTO_BYTES) {
      setPhotoError(trans("creatorSetup.basics.photoTooLarge"));
      return;
    }
    setPhotoError(undefined);
    // Until the upload endpoint exists the image travels as a data URL.
    const reader = new FileReader();
    reader.onload = () =>
      setValue("profile_image_url", String(reader.result), { shouldDirty: true });
    reader.readAsDataURL(file);
  };

  const submit = form.handleSubmit(
    (values) =>
      void save.execute({
        setup_step: CreatorSetupStep.Basics,
        profile: { ...values, headline: values.headline || null },
      }),
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <div className={cn(styles.root)}>
      <SetupColumns
        aside={
          <RailCard icon={CircleHelp} title={trans("creatorSetup.basics.rail.title")}>
            <RailFact label={trans("creatorSetup.basics.rail.cityLabel")}>
              {trans("creatorSetup.basics.rail.city")}
            </RailFact>
            <RailFact label={trans("creatorSetup.basics.rail.languageLabel")}>
              {trans("creatorSetup.basics.rail.language")}
            </RailFact>
            <RailFact label={trans("creatorSetup.basics.rail.visibleLabel")}>
              {trans("creatorSetup.basics.rail.visible")}
            </RailFact>
          </RailCard>
        }
      >
        <form ref={formRef} id="basics-form" onSubmit={submit} noValidate className="grid gap-6">
          <Card className="[--card-spacing:--spacing(6)]">
            <CardHeader>
              <CardTitle className="text-lg">{trans("creatorSetup.basics.basicsTitle")}</CardTitle>
              <CardDescription>
                {firstAccount
                  ? trans("creatorSetup.basics.basicsDescription", { handle: firstAccount.handle })
                  : trans("creatorSetup.basics.basicsDescriptionManual")}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <FieldGroup>
                <Controller
                  control={control}
                  name="profile_image_url"
                  render={({ field }) => (
                    <div className="flex flex-wrap items-center gap-4">
                      <Avatar className="size-16">
                        {field.value ? <AvatarImage src={field.value} alt="" /> : null}
                        <AvatarFallback className="bg-success text-lg font-semibold text-success-foreground">
                          {initials(watch("display_name"))}
                        </AvatarFallback>
                      </Avatar>
                      <div className="grid gap-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <Button
                            type="button"
                            variant="outline"
                            onClick={() => fileRef.current?.click()}
                          >
                            <Camera data-icon="inline-start" />
                            {trans("creatorSetup.basics.changePhoto")}
                          </Button>
                          {field.value ? (
                            <Button
                              type="button"
                              variant="ghost"
                              onClick={() => field.onChange(null)}
                            >
                              {trans("creatorSetup.basics.removePhoto")}
                            </Button>
                          ) : null}
                          <SourceBadge
                            source={profile.field_sources.profile_image_url}
                            edited={dirty.profile_image_url}
                          />
                        </div>
                        <p className="text-xs text-muted-foreground">
                          {trans("creatorSetup.basics.photoHint")}
                        </p>
                        <FormError id="photo-error" message={photoError} />
                      </div>
                      <input
                        ref={fileRef}
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        className="sr-only"
                        aria-label={trans("creatorSetup.basics.photo")}
                        onChange={onPhoto}
                      />
                    </div>
                  )}
                />

                <Controller
                  control={control}
                  name="display_name"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <div className="flex items-center justify-between gap-2">
                        <FieldLabel htmlFor="display_name">
                          {trans("creatorSetup.basics.displayName")}
                        </FieldLabel>
                        <SourceBadge
                          source={profile.field_sources.display_name}
                          edited={dirty.display_name}
                        />
                      </div>
                      <Input
                        id="display_name"
                        name={field.name}
                        value={field.value}
                        onChange={field.onChange}
                        onBlur={field.onBlur}
                        autoComplete="name"
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="display_name-error"
                      />
                      <FormError id="display_name-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />

                <Controller
                  control={control}
                  name="headline"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <div className="flex items-center justify-between gap-2">
                        <FieldLabel htmlFor="headline">
                          {trans("creatorSetup.basics.headline")}
                        </FieldLabel>
                        <SourceBadge
                          source={profile.field_sources.headline}
                          edited={dirty.headline}
                        />
                      </div>
                      <InputGroup>
                        <InputGroupInput
                          id="headline"
                          name={field.name}
                          value={field.value}
                          onChange={field.onChange}
                          onBlur={field.onBlur}
                          placeholder={trans("creatorSetup.basics.headlinePlaceholder")}
                          aria-invalid={fieldState.invalid || undefined}
                          aria-describedby="headline-hint headline-error"
                        />
                        <InputGroupAddon align="inline-end">
                          <InputGroupText
                            className={cn(
                              "tabular-nums",
                              headline.length > HEADLINE_MAX && "text-destructive",
                            )}
                          >
                            {trans("creatorSetup.basics.counter", {
                              count: headline.length,
                              max: HEADLINE_MAX,
                            })}
                          </InputGroupText>
                        </InputGroupAddon>
                      </InputGroup>
                      <FieldDescription id="headline-hint">
                        {trans("creatorSetup.basics.headlineHint")}
                      </FieldDescription>
                      <FormError id="headline-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
              </FieldGroup>
            </CardContent>
          </Card>

          <Card className="[--card-spacing:--spacing(6)]">
            <CardHeader>
              <CardTitle className="text-lg">{trans("creatorSetup.basics.whereTitle")}</CardTitle>
              <CardDescription>{trans("creatorSetup.basics.whereDescription")}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-5">
              <div className="grid gap-4 md:grid-cols-3">
                <Controller
                  control={control}
                  name="country_code"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <FieldLabel htmlFor="country_code">
                        {trans("creatorSetup.basics.country")}
                      </FieldLabel>
                      <Select
                        value={field.value}
                        onValueChange={(value) => {
                          field.onChange(value);
                          setValue("city", "", { shouldDirty: true });
                        }}
                      >
                        <SelectTrigger
                          id="country_code"
                          className="w-full"
                          aria-invalid={fieldState.invalid || undefined}
                        >
                          <SelectValue placeholder={trans("creatorSetup.basics.selectCountry")} />
                        </SelectTrigger>
                        <SelectContent>
                          {COUNTRIES.map((entry) => (
                            <SelectItem key={entry.code} value={entry.code}>
                              {trans(entry.labelKey)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormError id="country_code-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
                <Controller
                  control={control}
                  name="city"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <div className="flex items-center justify-between gap-2">
                        <FieldLabel htmlFor="city">{trans("creatorSetup.basics.city")}</FieldLabel>
                        <SourceBadge source={profile.field_sources.city} edited={dirty.city} />
                      </div>
                      <Select value={field.value} onValueChange={field.onChange}>
                        <SelectTrigger
                          id="city"
                          className="w-full"
                          aria-invalid={fieldState.invalid || undefined}
                          aria-describedby="city-error"
                        >
                          <MapPin className="text-muted-foreground" aria-hidden />
                          <SelectValue placeholder={trans("creatorSetup.basics.selectCity")} />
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
                <Controller
                  control={control}
                  name="travel_scope"
                  render={({ field }) => (
                    <Field>
                      <FieldLabel htmlFor="travel_scope">
                        {trans("creatorSetup.basics.travel")}
                      </FieldLabel>
                      <Select value={field.value} onValueChange={field.onChange}>
                        <SelectTrigger id="travel_scope" className="w-full">
                          <SelectValue placeholder={trans("creatorSetup.basics.selectTravel")} />
                        </SelectTrigger>
                        <SelectContent>
                          {TRAVEL_SCOPES.map((scope) => (
                            <SelectItem key={scope.value} value={scope.value}>
                              {trans(scope.labelKey)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </Field>
                  )}
                />
              </div>

              <Controller
                control={control}
                name="languages"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    <FieldLabel htmlFor="add-language">
                      {trans("creatorSetup.basics.languages")}
                    </FieldLabel>
                    <div className="flex flex-wrap items-center gap-2">
                      {field.value.map((code) => (
                        <Badge
                          key={code}
                          variant="outline"
                          className="h-7 gap-1.5 pr-1 pl-2.5 text-sm font-normal"
                        >
                          {languageLabel(code)}
                          <button
                            type="button"
                            onClick={() =>
                              field.onChange(field.value.filter((entry) => entry !== code))
                            }
                            aria-label={trans("creatorSetup.basics.removeLanguage", {
                              language: languageLabel(code),
                            })}
                            className="flex size-5 items-center justify-center rounded-full text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
                          >
                            <X className="size-3" aria-hidden />
                          </button>
                        </Badge>
                      ))}
                      {LANGUAGES.some((language) => !languages.includes(language.code)) ? (
                        <Select
                          value=""
                          onValueChange={(code) => field.onChange([...field.value, code])}
                        >
                          <SelectTrigger
                            id="add-language"
                            size="sm"
                            className="border-dashed"
                            aria-invalid={fieldState.invalid || undefined}
                            aria-describedby="languages-error"
                          >
                            <SelectValue placeholder={trans("creatorSetup.basics.addLanguage")} />
                          </SelectTrigger>
                          <SelectContent>
                            {LANGUAGES.filter((language) => !languages.includes(language.code)).map(
                              (language) => (
                                <SelectItem key={language.code} value={language.code}>
                                  {trans(language.labelKey)}
                                </SelectItem>
                              ),
                            )}
                          </SelectContent>
                        </Select>
                      ) : null}
                    </div>
                    <FormError id="languages-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />

              <Alert className="bg-muted/60">
                <Languages aria-hidden />
                <AlertDescription>{trans("creatorSetup.basics.languageRule")}</AlertDescription>
              </Alert>
            </CardContent>
          </Card>
        </form>

        <SetupFooter
          onBack={back ? () => goToStep(back) : undefined}
          formId="basics-form"
          saving={save.isLoading}
          error={save.error}
        />
      </SetupColumns>
    </div>
  );
}

export { BasicsPage as Component };
