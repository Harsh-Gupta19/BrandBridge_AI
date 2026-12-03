import { PLATFORMS } from "@/features/creators/setup/catalog";
import { trans, type TranslationKey } from "@/i18n";
import { Platform } from "@/services/Creators/types";

// Option lists for brand setup. Labels are i18n keys; stored values are stable codes.

/** Brand setup (D01) offers Instagram, YouTube and Bluesky; brands don't connect Facebook. */
export const BRAND_PLATFORMS = PLATFORMS.filter((info) => info.platform !== Platform.FACEBOOK);

export const BRAND_DESCRIPTION_MAX = 1500;
export const LOGO_MIN_PX = 200;
export const MAX_LOGO_BYTES = 2 * 1024 * 1024;
export const MAX_DOCUMENT_BYTES = 5 * 1024 * 1024;

export const INDUSTRIES: { value: string; labelKey: TranslationKey }[] = [
  { value: "food_beverage", labelKey: "brandSetup.industries.food_beverage" },
  { value: "beauty_personal_care", labelKey: "brandSetup.industries.beauty_personal_care" },
  { value: "fashion_apparel", labelKey: "brandSetup.industries.fashion_apparel" },
  { value: "health_fitness", labelKey: "brandSetup.industries.health_fitness" },
  { value: "consumer_electronics", labelKey: "brandSetup.industries.consumer_electronics" },
  { value: "home_kitchen", labelKey: "brandSetup.industries.home_kitchen" },
  { value: "finance", labelKey: "brandSetup.industries.finance" },
  { value: "education", labelKey: "brandSetup.industries.education" },
  { value: "travel_hospitality", labelKey: "brandSetup.industries.travel_hospitality" },
  { value: "gaming_entertainment", labelKey: "brandSetup.industries.gaming_entertainment" },
  { value: "other", labelKey: "brandSetup.industries.other" },
];

export function industryLabel(value: string | null) {
  const entry = INDUSTRIES.find((industry) => industry.value === value);
  return entry ? trans(entry.labelKey) : (value ?? "");
}

export const PRODUCT_CATEGORIES: { value: string; labelKey: TranslationKey }[] = [
  { value: "snacks", labelKey: "brandSetup.productCategories.snacks" },
  { value: "beverages", labelKey: "brandSetup.productCategories.beverages" },
  { value: "skincare", labelKey: "brandSetup.productCategories.skincare" },
  { value: "apparel", labelKey: "brandSetup.productCategories.apparel" },
  { value: "supplements", labelKey: "brandSetup.productCategories.supplements" },
  { value: "gadgets", labelKey: "brandSetup.productCategories.gadgets" },
  { value: "app_service", labelKey: "brandSetup.productCategories.app_service" },
  { value: "other", labelKey: "brandSetup.productCategories.other" },
];

export function productCategoryLabel(value: string | null) {
  const entry = PRODUCT_CATEGORIES.find((category) => category.value === value);
  return entry ? trans(entry.labelKey) : (value ?? "—");
}

/** default_payment_terms_days choices (0–120 allowed by ck_brand_payment_terms). */
export const PAYMENT_TERMS = [0, 7, 14, 30, 45, 60, 90];
