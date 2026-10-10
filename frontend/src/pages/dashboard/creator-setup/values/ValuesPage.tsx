import { zodResolver } from "@hookform/resolvers/zod";
import { Ban, CircleHelp, Eye, EyeOff, IdCard, Plus, Quote } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import {
  EXCLUSION_SUGGESTIONS,
  exclusionLabel,
  VALUES_STATEMENT_MAX,
} from "@/features/creators/setup/catalog";
import { initials } from "@/features/creators/setup/format";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import { CreatorSetupStep } from "@/services/Creators/types";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";

import { ChipInput } from "../ChipInput";
import { RailCard, RailVisibility } from "../RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";

import styles from "./ValuesPage.module.scss";

function createValuesSchema() {
  return zod.object({
    excluded_categories: zod.array(zod.string()),
    values_statement: zod
      .string()
      .max(
        VALUES_STATEMENT_MAX,
        trans("creatorSetup.values.validation.statementTooLong", { max: VALUES_STATEMENT_MAX }),
      ),
  });
}

type ValuesFormValues = zod.infer<ReturnType<typeof createValuesSchema>>;

// B08 · Values & publish, part 1: what the creator won't promote and what they stand for.
export function ValuesPage() {
  const { profile, goToStep } = useCreatorSetup();
  const save = useSaveStep();
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(createValuesSchema, []);
  const form = useForm<ValuesFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      excluded_categories: profile?.preferences.excluded_categories ?? [],
      values_statement: profile?.preferences.values_statement ?? "",
    },
  });
  const { control, watch, setValue } = form;

  if (!profile) return null;

  const excluded = watch("excluded_categories");
  const statement = watch("values_statement");
  const suggestions = EXCLUSION_SUGGESTIONS.filter((entry) => !excluded.includes(entry.value));

  const submit = form.handleSubmit(
    (values) =>
      void save.execute({
        setup_step: CreatorSetupStep.Values,
        preferences: {
          excluded_categories: values.excluded_categories,
          values_statement: values.values_statement.trim() || null,
        },
      }),
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <div className={cn(styles.root)}>
      <SetupColumns
        aside={
          <>
            <RailCard icon={Eye} title={trans("creatorSetup.values.rail.title")}>
              <RailVisibility
                title={trans("creatorSetup.values.rail.excluded")}
                hint={trans("creatorSetup.values.rail.excludedHint")}
                shown={false}
              />
              <RailVisibility
                title={trans("creatorSetup.values.rail.statement")}
                hint={trans("creatorSetup.values.rail.statementHint")}
                shown
              />
            </RailCard>
            <RailCard
              icon={CircleHelp}
              title={trans("creatorSetup.values.rail.whyTitle")}
              tone="muted"
            >
              <p>{trans("creatorSetup.values.rail.whyBody")}</p>
            </RailCard>
          </>
        }
      >
        <form ref={formRef} id="values-form" onSubmit={submit} noValidate className="grid gap-6">
          <Card className="[--card-spacing:--spacing(6)]">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-lg">
                <Ban className="size-4 text-muted-foreground" aria-hidden />
                {trans("creatorSetup.values.excludedTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className="grid gap-3">
              <Controller
                control={control}
                name="excluded_categories"
                render={({ field }) => (
                  <ChipInput
                    id="excluded"
                    values={field.value}
                    onChange={field.onChange}
                    renderLabel={exclusionLabel}
                    max={20}
                    label={trans("creatorSetup.values.excludedTitle")}
                    placeholder={trans("creatorSetup.values.excludedPlaceholder")}
                    describedBy="excluded-hint"
                  />
                )}
              />
              {suggestions.length ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-muted-foreground">
                    {trans("creatorSetup.values.suggestionsLabel")}
                  </span>
                  {suggestions.map((suggestion) => (
                    <Button
                      key={suggestion.value}
                      type="button"
                      variant="outline"
                      size="xs"
                      className="rounded-full border-dashed"
                      onClick={() =>
                        setValue("excluded_categories", [...excluded, suggestion.value], {
                          shouldDirty: true,
                        })
                      }
                      aria-label={trans("creatorSetup.values.addSuggestion", {
                        item: trans(suggestion.labelKey),
                      })}
                    >
                      <Plus data-icon="inline-start" />
                      {trans(suggestion.labelKey)}
                    </Button>
                  ))}
                </div>
              ) : null}
              <p
                id="excluded-hint"
                className="flex items-center gap-2 text-xs text-muted-foreground"
              >
                <EyeOff className="size-3.5" aria-hidden />
                {trans("creatorSetup.values.excludedHint")}
              </p>
            </CardContent>
          </Card>

          <Card className="[--card-spacing:--spacing(6)]">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-lg">
                <Quote className="size-4 text-muted-foreground" aria-hidden />
                {trans("creatorSetup.values.standTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <Controller
                control={control}
                name="values_statement"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    <FieldLabel htmlFor="values_statement">
                      {trans("creatorSetup.values.standLabel")}
                      <span className="font-normal text-muted-foreground">
                        {trans("creatorSetup.values.optional")}
                      </span>
                    </FieldLabel>
                    <Textarea
                      id="values_statement"
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      rows={3}
                      placeholder={trans("creatorSetup.values.standPlaceholder")}
                      aria-invalid={fieldState.invalid || undefined}
                      aria-describedby="values_statement-hint values_statement-error values_statement-count"
                    />
                    <div className="flex items-start justify-between gap-4">
                      <FieldDescription id="values_statement-hint">
                        {trans("creatorSetup.values.standHint")}
                      </FieldDescription>
                      <span
                        id="values_statement-count"
                        className={cn(
                          "shrink-0 text-xs tabular-nums",
                          field.value.length > VALUES_STATEMENT_MAX
                            ? "text-destructive"
                            : "text-muted-foreground",
                        )}
                      >
                        {trans("creatorSetup.basics.counter", {
                          count: field.value.length,
                          max: VALUES_STATEMENT_MAX,
                        })}
                      </span>
                    </div>
                    <FormError id="values_statement-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />
            </CardContent>
          </Card>

          <Card className="[--card-spacing:--spacing(6)]">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-lg">
                <IdCard className="size-4 text-muted-foreground" aria-hidden />
                {trans("creatorSetup.values.previewTitle")}
              </CardTitle>
              <CardDescription>{trans("creatorSetup.values.previewDescription")}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3">
              <div className="grid gap-3 rounded-lg border p-4" aria-live="polite">
                <div className="flex items-center gap-3">
                  <Avatar size="lg">
                    {profile.profile_image_url ? (
                      <AvatarImage src={profile.profile_image_url} alt="" />
                    ) : null}
                    <AvatarFallback className="bg-success font-semibold text-success-foreground">
                      {initials(profile.display_name)}
                    </AvatarFallback>
                  </Avatar>
                  <p className="text-sm">
                    <span className="font-semibold">{profile.display_name}</span>
                    {profile.headline ? (
                      <span className="text-muted-foreground"> · {profile.headline}</span>
                    ) : null}
                  </p>
                </div>
                <blockquote
                  className={cn(
                    "rounded-r-lg border-l-4 border-success bg-success/10 px-4 py-3 text-sm",
                    !statement.trim() && "text-muted-foreground italic",
                  )}
                >
                  {statement.trim()
                    ? `“${statement.trim()}”`
                    : trans("creatorSetup.values.previewEmpty")}
                </blockquote>
              </div>
              <p className="flex items-center gap-2 text-xs text-muted-foreground">
                <EyeOff className="size-3.5" aria-hidden />
                {trans("creatorSetup.values.previewNote")}
              </p>
            </CardContent>
          </Card>
        </form>

        <SetupFooter
          onBack={() => goToStep(CreatorSetupStep.RatesAvailability)}
          formId="values-form"
          saving={save.isLoading}
          error={save.error}
        />
      </SetupColumns>
    </div>
  );
}

export { ValuesPage as Component };
