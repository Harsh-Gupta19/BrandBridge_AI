import { z as zod } from "zod";

import { trans } from "@/i18n";

/** brand_products.description: the API accepts up to this many characters. */
export const PRODUCT_DESCRIPTION_MAX = 1000;

/** A product description: optional, trimmed, at most PRODUCT_DESCRIPTION_MAX characters. */
export function createDescriptionSchema() {
  return zod
    .string()
    .trim()
    .max(
      PRODUCT_DESCRIPTION_MAX,
      trans("brandSetup.products.validation.descriptionTooLong", { max: PRODUCT_DESCRIPTION_MAX }),
    );
}
