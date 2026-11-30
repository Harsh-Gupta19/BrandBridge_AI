import { zodResolver } from "@hookform/resolvers/zod";
import {
  BadgeCheck,
  CircleAlert,
  Coffee,
  Eye,
  History,
  Lock,
  Package,
  Pencil,
  Plug,
  Plus,
  Trash2,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";

import { FormError } from "@/components/FormError";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldLabel,
  FieldTitle,
} from "@/components/ui/field";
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
import { Switch } from "@/components/ui/switch";
import {
  audienceText,
  COLLABORATION_TYPES,
  collaborationLabel,
  platformName,
  REPLY_OPTIONS,
  unconnectedRatePlatforms,
} from "@/features/creators/setup/catalog";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { trans } from "@/i18n";
import {
  CreatorSetupStep,
  Platform,
  type RateBundle,
  SocialAccountStatus,
} from "@/services/Creators/types";
import { formatCurrency } from "@/utils/formatCurrency";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { RailCard, RailVisibility } from "../RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";
import { AvailabilityPanel } from "./AvailabilityPanel";
import { BundleDialog } from "./BundleDialog";
import { RateTable } from "./RateTable";
import {
  bundleItemised,
  bundleRows,
  bundleSummary,
  createRatesSchema,
  parseAmount,
  pricedRows,
  type RatesFormValues,
  ratesDefaults,
  savingPercent,
  takesPaidWork,
} from "./ratesForm";

import styles from "./RatesAvailabilityPage.module.scss";

// YouTube's long-form price usually anchors a deal, so it is listed first.
const PLATFORM_ORDER = [Platform.YouTube, Platform.Instagram, Platform.Bluesky];

// Rates & availability, one screen: floor and capacity, collaboration types (ticking Paid shows
// the price list per platform and the bundles), a break switch, and the dates the creator is free.
export function RatesAvailabilityPage() {
  const { profile, goToStep } = useCreatorSetup();
  const save = useSaveStep();
  const formRef = useRef<HTMLFormElement>(null);
  const [bundleDialog, setBundleDialog] = useState<{ bundle?: RateBundle } | null>(null);
  const schema = useMemo(createRatesSchema, []);
  const form = useForm<RatesFormValues>({
    resolver: zodResolver(schema),
    defaultValues: profile ? ratesDefaults(profile) : undefined,
  });
  const { control, watch, setValue, formState } = form;

  if (!profile) return null;

  const values = watch();
  const paid = takesPaidWork(values.collaboration_types);
  // Every offered format can go in a bundle; the priced ones give the card its "From" price.
  const rows = bundleRows(values.rates);
  const priced = pricedRows(values.rates);
  const cheapest = priced.length ? Math.min(...priced.map((row) => row.amount)) : null;
  const connected = PLATFORM_ORDER.map((platform) =>
    profile.social_accounts.find((account) => account.platform === platform),
  );
  // Saved rates on a platform she has not connected still price her deliverables (decision of
  // 1 Dec 2026): they are listed, greyed out and editable, never hidden.
  const unconnectedWithRates = unconnectedRatePlatforms(profile);
  const ratesErrors = formState.errors.rates as
    ({ message?: string; root?: { message?: string } } & unknown[]) | undefined;
  const ratesError = ratesErrors?.root?.message ?? ratesErrors?.message;

  // After a failed save, say what's missing next to the button — the fields can be far above.
  const missing = [
    formState.errors.min_rate_inr && trans("creatorSetup.rates.minimum"),
    formState.errors.max_campaigns_month && trans("creatorSetup.rates.maxCampaigns"),
    formState.errors.responds_within_hours && trans("creatorSetup.rates.replyWithin"),
    formState.errors.collaboration_types && trans("creatorSetup.rates.collabTitle"),
    ratesErrors && trans("creatorSetup.rates.errorRates"),
  ].filter((entry): entry is string => Boolean(entry));

  const submit = form.handleSubmit(
    (data) =>
      void save.execute({
        setup_step: CreatorSetupStep.RatesAvailability,
        preferences: {
          min_rate_inr: data.min_rate_inr,
          max_campaigns_month: data.max_campaigns_month,
          responds_within_hours: data.responds_within_hours,
          collaboration_types: data.collaboration_types,
          is_paused: data.is_paused,
        },
        // Without paid work there is no price list: saving clears any earlier prices.
        rate_card: takesPaidWork(data.collaboration_types)
          ? {
              items: data.rates.map((rate) =>
                rate.offered ? rate : { ...rate, rate_amount: null },
              ),
              // A bundle only makes sense while every format in it is still offered.
              bundles: data.bundles.filter((bundle) =>
                bundle.items.every((item) =>
                  pricedRows(data.rates).some((row) => row.key === item.rate_key),
                ),
              ),
            }
          : { items: [], bundles: [] },
        availability: data.availability,
      }),
    () => focusFirstInvalid(formRef.current),
  );

  const upsertBundle = (bundle: RateBundle) => {
    const others = values.bundles.filter((entry) => entry.id !== bundle.id);
    const index = values.bundles.findIndex((entry) => entry.id === bundle.id);
    const next = [...others];
    next.splice(index === -1 ? next.length : index, 0, bundle);
    setValue("bundles", next, { shouldDirty: true });
  };

  return (
    <div className={styles.root}>
      <SetupColumns
        aside={
          <>
            <RailCard icon={Eye} title={trans("creatorSetup.rates.rail.title")}>
              <RailVisibility
                title={trans("creatorSetup.rates.rail.minimum")}
                hint={trans("creatorSetup.rates.rail.minimumHint")}
                shown={false}
              />
              <RailVisibility
                title={trans("creatorSetup.rates.rail.capacity")}
                hint={trans("creatorSetup.rates.rail.capacityHint")}
                shown={false}
              />
              <RailVisibility
                title={trans("creatorSetup.rates.rail.reply")}
                hint={
                  values.responds_within_hours
                    ? trans("creatorSetup.rates.rail.replyHint", {
                        hours: values.responds_within_hours,
                      })
                    : trans("creatorSetup.rates.rail.replyHintEmpty")
                }
                shown
              />
              <RailVisibility
                title={trans("creatorSetup.rates.rail.collab")}
                hint={
                  values.collaboration_types.length
                    ? trans("creatorSetup.rates.rail.collabHint", {
                        types: values.collaboration_types.map(collaborationLabel).join(" · "),
                      })
                    : trans("creatorSetup.rates.rail.collabHintEmpty")
                }
                shown
              />
              <RailVisibility
                title={trans("creatorSetup.rates.rail.rates")}
                hint={
                  cheapest != null
                    ? trans("creatorSetup.rates.rail.ratesHint", {
                        amount: formatCurrency(cheapest),
                      })
                    : trans("creatorSetup.rates.rail.ratesHintEmpty")
                }
                shown
              />
              <RailVisibility
                title={trans("creatorSetup.rates.rail.dates")}
                hint={trans("creatorSetup.rates.rail.datesHint")}
                shown
              />
            </RailCard>
            <RailCard
              icon={History}
              title={trans("creatorSetup.rates.rail.changeTitle")}
              tone="muted"
            >
              <p>{trans("creatorSetup.rates.rail.changeBody")}</p>
            </RailCard>
          </>
        }
      >
        <form ref={formRef} id="rates-form" onSubmit={submit} noValidate className={common.stackLarge}>
          {/* 1 · Floor and capacity */}
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("creatorSetup.rates.floorTitle")}</CardTitle>
              <CardDescription>{trans("creatorSetup.rates.floorDescription")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stackLarge}>
              <div className={styles.limits}>
                <Controller
                  control={control}
                  name="min_rate_inr"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <div className={common.rowBetween}>
                        <FieldLabel htmlFor="min_rate_inr">
                          {trans("creatorSetup.rates.minimum")}
                        </FieldLabel>
                        <Badge variant="secondary">
                          <Lock aria-hidden />
                          {trans("creatorSetup.rates.private")}
                        </Badge>
                      </div>
                      <InputGroup>
                        <InputGroupAddon>
                          <InputGroupText>₹</InputGroupText>
                        </InputGroupAddon>
                        <InputGroupInput
                          id="min_rate_inr"
                          inputMode="numeric"
                          name={field.name}
                          value={field.value ?? ""}
                          onChange={(event) => field.onChange(parseAmount(event.target.value))}
                          onBlur={field.onBlur}
                          aria-invalid={fieldState.invalid || undefined}
                          aria-describedby="min_rate_inr-hint min_rate_inr-error"
                        />
                      </InputGroup>
                      <FieldDescription id="min_rate_inr-hint">
                        {trans("creatorSetup.rates.minimumHint")}
                      </FieldDescription>
                      <FormError id="min_rate_inr-error" message={fieldState.error?.message} />
                    </Field>
                  )}
                />
                <Controller
                  control={control}
                  name="max_campaigns_month"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <FieldLabel htmlFor="max_campaigns_month">
                        {trans("creatorSetup.rates.maxCampaigns")}
                      </FieldLabel>
                      <Input
                        id="max_campaigns_month"
                        inputMode="numeric"
                        name={field.name}
                        value={field.value ?? ""}
                        onChange={(event) =>
                          field.onChange(parseAmount(event.target.value.slice(0, 2)))
                        }
                        onBlur={field.onBlur}
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="max_campaigns_month-hint max_campaigns_month-error"
                      />
                      <FieldDescription id="max_campaigns_month-hint">
                        {field.value != null
                          ? trans("creatorSetup.rates.maxCampaignsHint", { count: field.value })
                          : trans("creatorSetup.rates.maxCampaignsHintEmpty")}
                      </FieldDescription>
                      <FormError
                        id="max_campaigns_month-error"
                        message={fieldState.error?.message}
                      />
                    </Field>
                  )}
                />
                <Controller
                  control={control}
                  name="responds_within_hours"
                  render={({ field, fieldState }) => (
                    <Field data-invalid={fieldState.invalid || undefined}>
                      <FieldLabel htmlFor="responds_within_hours">
                        {trans("creatorSetup.rates.replyWithin")}
                      </FieldLabel>
                      <Select
                        value={field.value != null ? String(field.value) : ""}
                        onValueChange={(value) => field.onChange(Number(value))}
                      >
                        <SelectTrigger
                          id="responds_within_hours"
                          className={common.fullWidth}
                          aria-invalid={fieldState.invalid || undefined}
                          aria-describedby="responds_within_hours-hint responds_within_hours-error"
                        >
                          <SelectValue placeholder={trans("creatorSetup.rates.replyPlaceholder")} />
                        </SelectTrigger>
                        <SelectContent>
                          {REPLY_OPTIONS.map((hours) => (
                            <SelectItem key={hours} value={String(hours)}>
                              {trans("creatorSetup.rates.replyOption", { hours })}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FieldDescription id="responds_within_hours-hint">
                        {trans("creatorSetup.rates.replyHint")}
                      </FieldDescription>
                      <FormError
                        id="responds_within_hours-error"
                        message={fieldState.error?.message}
                      />
                    </Field>
                  )}
                />
              </div>

              {/* 2 · Collaboration types: ticking Paid shows the rates */}
              <Controller
                control={control}
                name="collaboration_types"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    <FieldTitle id="collab-label">
                      {trans("creatorSetup.rates.collabTitle")}
                    </FieldTitle>
                    <div
                      role="group"
                      aria-labelledby="collab-label"
                      className={styles.collaborationTypes}
                    >
                      {COLLABORATION_TYPES.map((type) => {
                        const id = `collab-${type.value}`;
                        return (
                          <FieldLabel key={type.value} htmlFor={id}>
                            <Field orientation="horizontal">
                              <Checkbox
                                id={id}
                                checked={field.value.includes(type.value)}
                                aria-invalid={fieldState.invalid || undefined}
                                onCheckedChange={(next) =>
                                  field.onChange(
                                    next
                                      ? [...field.value, type.value]
                                      : field.value.filter((value) => value !== type.value),
                                  )
                                }
                              />
                              <FieldContent>
                                <FieldTitle>{trans(type.labelKey)}</FieldTitle>
                                <FieldDescription className={styles.collaborationHint}>
                                  {trans(type.hintKey)}
                                </FieldDescription>
                              </FieldContent>
                            </Field>
                          </FieldLabel>
                        );
                      })}
                    </div>
                    <FieldDescription>{trans("creatorSetup.rates.collabHint")}</FieldDescription>
                    <FormError id="collab-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />
            </CardContent>
          </Card>

          {/* 3 · Rates, per platform */}
          <section className={common.stackMedium} aria-labelledby="rates-title">
            <div className={common.stackTight}>
              <h2 id="rates-title" className={common.sectionHeading}>
                {trans("creatorSetup.rates.ratesTitle")}
              </h2>
              <p className={common.mutedText}>
                {trans("creatorSetup.rates.ratesDescription")}
              </p>
            </div>
            {!paid ? (
              <Alert className={styles.ratesLocked}>
                <Lock className={styles.ratesLockedIcon} aria-hidden />
                <AlertDescription className={styles.ratesLockedText}>
                  {trans("creatorSetup.rates.ratesLocked")}
                </AlertDescription>
              </Alert>
            ) : (
              <div className={mergeClassProp(common.stackMedium, common.reveal)}>
                {PLATFORM_ORDER.map((platform, position) => {
                  const account = connected[position];
                  const indexes = values.rates
                    .map((rate, index) => (rate.platform === platform ? index : -1))
                    .filter((index) => index >= 0);
                  const connect = (
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => goToStep(CreatorSetupStep.ConnectAccounts)}
                    >
                      <Plug data-icon="inline-start" />
                      {trans("creatorSetup.rates.connectPlatform", {
                        platform: platformName(platform),
                      })}
                    </Button>
                  );
                  if (!account && unconnectedWithRates.has(platform) && indexes.length) {
                    return (
                      <RateTable
                        key={platform}
                        control={control}
                        indexes={indexes}
                        icon={<PlatformIcon platform={platform} variant="tile" />}
                        title={platformName(platform)}
                        description={trans("creatorSetup.rates.unconnectedRates", {
                          platform: platformName(platform),
                        })}
                        note={trans("creatorSetup.rates.unconnectedRatesHint", {
                          platform: platformName(platform),
                        })}
                        badge={
                          <Badge variant="secondary">
                            {trans("creatorSetup.rates.notConnected")}
                          </Badge>
                        }
                        muted
                        action={connect}
                        floor={values.min_rate_inr}
                      />
                    );
                  }
                  if (!account) {
                    return (
                      <Card key={platform} size="sm">
                        <CardContent className={styles.unconnected}>
                          <PlatformIcon platform={platform} variant="tile" />
                          <div className={common.textColumn}>
                            <p className={styles.unconnectedName}>
                              {platformName(platform)}
                              <Badge variant="secondary">
                                {trans("creatorSetup.rates.notConnected")}
                              </Badge>
                            </p>
                            <p className={common.hint}>
                              {trans("creatorSetup.rates.connectToPrice", {
                                platform: platformName(platform),
                              })}
                            </p>
                          </div>
                          {connect}
                        </CardContent>
                      </Card>
                    );
                  }
                  const offered = indexes.filter((index) => values.rates[index].offered).length;
                  return (
                    <RateTable
                      key={platform}
                      control={control}
                      indexes={indexes}
                      icon={<PlatformIcon platform={platform} variant="tile" />}
                      title={platformName(platform)}
                      description={trans("creatorSetup.rates.platformMeta", {
                        audience: audienceText(platform, account.metrics?.followers ?? null),
                        offered,
                        total: indexes.length,
                      })}
                      badge={
                        account.status === SocialAccountStatus.Verified ? (
                          <Badge className={common.badgeSuccess}>
                            <BadgeCheck aria-hidden />
                            {trans("creatorSetup.connect.status.verified")}
                          </Badge>
                        ) : null
                      }
                      floor={values.min_rate_inr}
                    />
                  );
                })}
                {(() => {
                  const indexes = values.rates
                    .map((rate, index) => (rate.platform === null ? index : -1))
                    .filter((index) => index >= 0);
                  if (!indexes.length) return null;
                  return (
                    <RateTable
                      control={control}
                      indexes={indexes}
                      icon={
                        <span className={styles.ownFormatsIcon}>
                          <Package className={common.iconMuted} aria-hidden />
                        </span>
                      }
                      title={trans("creatorSetup.rates.ownFormatsTitle")}
                      description={trans("creatorSetup.rates.ownFormatsMeta", {
                        offered: indexes.filter((index) => values.rates[index].offered).length,
                        total: indexes.length,
                      })}
                      floor={values.min_rate_inr}
                    />
                  );
                })()}
                <FormError id="rates-error" message={ratesError} />

                {/* 4 · Bundles */}
                <Card className={common.cardRoomy}>
                  <CardHeader>
                    <CardTitle className={styles.bundlesTitle}>
                      {trans("creatorSetup.rates.bundlesTitle")}
                    </CardTitle>
                    <CardDescription>
                      {trans("creatorSetup.rates.bundlesDescription")}
                    </CardDescription>
                  </CardHeader>
                  <CardContent className={common.stack}>
                    {values.bundles.map((bundle, index) => {
                      const itemised = bundleItemised(bundle, rows);
                      const saving = savingPercent(bundle.price_inr, itemised);
                      return (
                        <div
                          key={bundle.id}
                          className={styles.bundle}
                        >
                          <Controller
                            control={control}
                            name={`bundles.${index}.active`}
                            render={({ field }) => (
                              <Switch
                                checked={field.value}
                                onCheckedChange={field.onChange}
                                aria-label={trans("creatorSetup.rates.bundleActive", {
                                  name: bundle.name,
                                })}
                                className={common.successSwitch}
                              />
                            )}
                          />
                          <div className={common.textColumn}>
                            <p className={styles.bundleName}>{bundle.name}</p>
                            <p className={styles.bundleContents}>
                              {/* An unnamed bundle is already called by its contents. */}
                              {bundle.name !== bundleSummary(bundle, rows) ? (
                                <span>{bundleSummary(bundle, rows)} ·</span>
                              ) : null}
                              {itemised ? (
                                <span className={styles.bundleItemised}>
                                  {trans("creatorSetup.rates.itemised", {
                                    amount: formatCurrency(itemised),
                                  })}
                                </span>
                              ) : null}
                            </p>
                          </div>
                          <span className={styles.bundlePrice}>
                            {formatCurrency(bundle.price_inr)}
                          </span>
                          {saving ? (
                            <Badge className={common.badgeSuccess}>
                              {trans("creatorSetup.rates.saves", { percent: saving })}
                            </Badge>
                          ) : null}
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            onClick={() => setBundleDialog({ bundle })}
                            aria-label={trans("creatorSetup.rates.editBundle", {
                              name: bundle.name,
                            })}
                          >
                            <Pencil />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            className={styles.removeBundle}
                            onClick={() =>
                              setValue(
                                "bundles",
                                values.bundles.filter((entry) => entry.id !== bundle.id),
                                { shouldDirty: true },
                              )
                            }
                            aria-label={trans("creatorSetup.rates.removeBundle", {
                              name: bundle.name,
                            })}
                          >
                            <Trash2 />
                          </Button>
                        </div>
                      );
                    })}
                    <div className={styles.addBundle}>
                      <Button
                        type="button"
                        variant="outline"
                        disabled={rows.length === 0}
                        onClick={() => setBundleDialog({})}
                      >
                        <Plus data-icon="inline-start" />
                        {trans("creatorSetup.rates.addBundle")}
                      </Button>
                      {rows.length === 0 ? (
                        <span className={common.hint}>
                          {trans("creatorSetup.rates.bundleNeedsRates")}
                        </span>
                      ) : null}
                    </div>
                  </CardContent>
                </Card>
              </div>
            )}
          </section>

          <Controller
            control={control}
            name="is_paused"
            render={({ field }) => (
              <div className={common.stack}>
                <FieldLabel htmlFor="is_paused" className={styles.breakSwitch}>
                  <Field orientation="horizontal">
                    <Switch id="is_paused" checked={field.value} onCheckedChange={field.onChange} />
                    <FieldContent>
                      <FieldTitle>
                        <Coffee className={common.iconMuted} aria-hidden />
                        {trans("creatorSetup.rates.breakTitle")}
                      </FieldTitle>
                      <FieldDescription>{trans("creatorSetup.rates.breakHint")}</FieldDescription>
                    </FieldContent>
                  </Field>
                </FieldLabel>
                {field.value ? (
                  <Alert className={styles.paused}>
                    <Coffee className={styles.pausedIcon} aria-hidden />
                    <AlertTitle>{trans("creatorSetup.rates.pausedTitle")}</AlertTitle>
                    <AlertDescription>{trans("creatorSetup.rates.pausedBody")}</AlertDescription>
                  </Alert>
                ) : null}
              </div>
            )}
          />

          {/* 6 · Availability — switched off while the creator is on a break */}
          <Controller
            control={control}
            name="availability"
            render={({ field }) => (
              <AvailabilityPanel
                value={field.value}
                onChange={field.onChange}
                disabled={values.is_paused}
              />
            )}
          />

          {formState.submitCount > 0 && missing.length ? (
            <Alert variant="destructive" aria-live="polite">
              <CircleAlert aria-hidden />
              <AlertTitle>{trans("creatorSetup.rates.errorSummaryTitle")}</AlertTitle>
              <AlertDescription>
                <p>{trans("creatorSetup.rates.errorSummaryBody")}</p>
                <ul className={styles.missingList}>
                  {missing.map((entry) => (
                    <li key={entry}>{entry}</li>
                  ))}
                </ul>
              </AlertDescription>
            </Alert>
          ) : null}
        </form>

        <SetupFooter
          onBack={() => goToStep(CreatorSetupStep.Content)}
          formId="rates-form"
          saving={save.isLoading}
          error={save.error}
        />
      </SetupColumns>

      {bundleDialog ? (
        <BundleDialog
          open
          onOpenChange={(open) => !open && setBundleDialog(null)}
          bundle={bundleDialog.bundle}
          rows={rows}
          onSave={upsertBundle}
        />
      ) : null}
    </div>
  );
}

export { RatesAvailabilityPage as Component };
