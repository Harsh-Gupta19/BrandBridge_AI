import { trans, type TranslationKey, type TransValues } from "@/i18n";

/**
 * A count with the right noun form: `one` when the count is exactly 1, otherwise `many`.
 *   plural(1, "wall.commentsOne", "wall.comments")   -> "1 comment"
 *   plural(4, "wall.commentsOne", "wall.comments")   -> "4 comments"
 * Both templates receive the count as `$n`, `$count` and `$used`, plus any extra values.
 */
export function plural(
  count: number,
  one: TranslationKey,
  many: TranslationKey,
  values: TransValues = {},
): string {
  return trans(count === 1 ? one : many, { ...values, n: count, count, used: count });
}
