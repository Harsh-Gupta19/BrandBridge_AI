import { z as zod } from "zod";

import { buildRateRows, rateKey, rateLabel } from "@/features/creators/setup/catalog";
import { trans } from "@/i18n";
import {
  type AvailabilityRange,
  CollaborationType,
  ContentType,
  type CreatorProfile,
  type RateBundle,
  type RateCardItem,
  RateFormat,
} from "@/services/Creators/types";
import { Platform } from "@/services/Social/types";

// Form model and rules for the Rates & availability step.

const rateSchema = zod.object({
  format: zod.nativeEnum(RateFormat),
  platform: zod.nativeEnum(Platform).nullable(),
  content_type: zod.nativeEnum(ContentType),
  label: zod.string().nullable(),
  offered: zod.boolean(),
  rate_amount: zod.number().int().nonnegative().nullable(),
  is_negotiable: zod.boolean(),
  usage_days: zod.number().int().nullable(),
});

export function createRatesSchema() {
  return zod
    .object({
      min_rate_inr: zod.number().int().nonnegative().nullable(),
      max_campaigns_month: zod.number().int().nullable(),
      responds_within_hours: zod.number().int().nullable(),
      collaboration_types: zod.array(zod.nativeEnum(CollaborationType)),
      rates: zod.array(rateSchema),
      bundles: zod.array(zod.custom<RateBundle>()),
      availability: zod.array(zod.custom<AvailabilityRange>()),
      is_paused: zod.boolean(),
    })
    .superRefine((values, context) => {
      if (values.min_rate_inr == null) {
        context.addIssue({
          code: "custom",
          path: ["min_rate_inr"],
          message: trans("creatorSetup.rates.validation.minimumRequired"),
        });
      }
      if (values.max_campaigns_month == null) {
        context.addIssue({
          code: "custom",
          path: ["max_campaigns_month"],
          message: trans("creatorSetup.rates.validation.capacityRequired"),
        });
      } else if (values.max_campaigns_month < 0 || values.max_campaigns_month > 30) {
        context.addIssue({
          code: "custom",
          path: ["max_campaigns_month"],
          message: trans("creatorSetup.rates.validation.capacityRange"),
        });
      }
      if (values.responds_within_hours == null) {
        context.addIssue({
          code: "custom",
          path: ["responds_within_hours"],
          message: trans("creatorSetup.rates.validation.replyRequired"),
        });
      }
      if (!values.collaboration_types.length) {
        context.addIssue({
          code: "custom",
          path: ["collaboration_types"],
          message: trans("creatorSetup.rates.validation.collabRequired"),
        });
      }
      // Rates are only shown, and only needed, for paid work.
      if (!takesPaidWork(values.collaboration_types)) return;
      values.rates.forEach((rate, index) => {
        if (rate.offered && !rate.rate_amount) {
          context.addIssue({
            code: "custom",
            path: ["rates", index, "rate_amount"],
            message: trans("creatorSetup.rates.validation.rateRequired"),
          });
        }
      });
      if (!values.rates.some((rate) => rate.offered && rate.rate_amount)) {
        context.addIssue({
          code: "custom",
          // `root`: react-hook-form keeps an array's own error there.
          path: ["rates", "root"],
          message: trans("creatorSetup.rates.validation.atLeastOneRate"),
        });
      }
    });
}

export type RatesFormValues = zod.infer<ReturnType<typeof createRatesSchema>>;

export function ratesDefaults(profile: CreatorProfile): RatesFormValues {
  const prefs = profile.preferences;
  return {
    min_rate_inr: prefs.min_rate_inr,
    max_campaigns_month: prefs.max_campaigns_month,
    responds_within_hours: prefs.responds_within_hours,
    collaboration_types: prefs.collaboration_types,
    rates: buildRateRows(profile),
    bundles: profile.bundles,
    availability: profile.availability,
    is_paused: prefs.is_paused,
  };
}

/** "12,000" / "12000" -> 12000; empty -> null. */
export function parseAmount(text: string): number | null {
  const digits = text.replace(/\D/g, "").slice(0, 9);
  return digits ? Number(digits) : null;
}

/** Paid work is what the price list is for; it stays hidden until Paid is ticked. */
export function takesPaidWork(types: CollaborationType[]) {
  return types.includes(CollaborationType.Paid);
}

/**
 * The rows a bundle can be built from: every offered format, priced or not yet. Saving the
 * page still needs a price on each offered format.
 */
export function bundleRows(rates: RateCardItem[]) {
  return rates
    .filter((rate) => rate.offered)
    .map((rate) => ({
      key: rateKey(rate),
      label: rateLabel(rate),
      platform: rate.platform,
      amount: rate.rate_amount,
    }));
}

/** Offered and priced rows: what the card's "From" price and the saved bundles use. */
export function pricedRows(rates: RateCardItem[]) {
  return rates
    .filter((rate) => rate.offered && rate.rate_amount)
    .map((rate) => ({
      key: rateKey(rate),
      label: rateLabel(rate),
      platform: rate.platform,
      amount: rate.rate_amount ?? 0,
    }));
}

export type PricedRow = ReturnType<typeof bundleRows>[number];

export function bundleItemised(bundle: Pick<RateBundle, "items">, rows: PricedRow[]) {
  return bundle.items.reduce((sum, item) => {
    const row = rows.find((entry) => entry.key === item.rate_key);
    return sum + (row?.amount ?? 0) * item.quantity;
  }, 0);
}

export function bundleSummary(bundle: Pick<RateBundle, "items">, rows: PricedRow[]) {
  return bundle.items
    .filter((item) => item.quantity > 0)
    .map((item) =>
      trans("creatorSetup.bundle.summaryPart", {
        quantity: item.quantity,
        format: rows.find((row) => row.key === item.rate_key)?.label ?? item.rate_key,
      }),
    )
    .join(" + ");
}

export function savingPercent(price: number, itemised: number) {
  return itemised > 0 && price < itemised ? Math.round(((itemised - price) / itemised) * 100) : 0;
}
