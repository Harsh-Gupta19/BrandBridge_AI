import { en } from "./en";

// Every leaf of `en` as a dot path: "auth.login.title" | "nav.home" | …
type LeafPaths<T, Prefix extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? `${Prefix}${K}`
    : LeafPaths<T[K], `${Prefix}${K}.`>;
}[keyof T & string];

// Same shape as `en` with every leaf a string. Use it to type new locale files: `export const hi: Dictionary = {…}`.
type DeepStrings<T> = { [K in keyof T]: T[K] extends string ? string : DeepStrings<T[K]> };

export type Dictionary = DeepStrings<typeof en>;
export type TranslationKey = LeafPaths<typeof en>;
export type TransValues = Record<string, string | number>;

const dictionaries = { en } satisfies Record<string, Dictionary>;
export type Locale = keyof typeof dictionaries;

let activeLocale: Locale = "en";

export function setLocale(locale: Locale) {
  activeLocale = locale;
}

// `<tag/>` (group 1) or `<tag>inner</tag>` (groups 2 and 3). Tags don't nest.
export const TAG_PATTERN = /<(\w+)\s*\/>|<(\w+)>([\s\S]*?)<\/\2>/g;

/** Raw template for a key, or `undefined` when the key is missing. */
export function lookup(key: TranslationKey): string | undefined {
  let node: unknown = dictionaries[activeLocale];
  for (const part of key.split(".")) {
    node = node && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined;
  }
  if (typeof node === "string") return node;
  if (import.meta.env.DEV) console.warn(`[i18n] Missing translation key "${key}"`);
  return undefined;
}

/** Replaces `$name` with `values.name`. Unknown names are left as-is so mistakes are visible. */
export function interpolate(template: string, values?: TransValues) {
  if (!values) return template;
  return template.replace(/\$(\w+)/g, (match, name: string) =>
    name in values ? String(values[name]) : match,
  );
}

/**
 * Translate a key to plain text.
 *   trans("auth.login.title")                          -> "Welcome back"
 *   trans("auth.validation.passwordTooShort", { min: 8 }) -> "Use at least 8 characters"
 *   "Hi, I am <user/>" with { user: "Priya" }           -> "Hi, I am Priya"
 * Tags without a value keep their inner text. Use <Trans> when a tag must render a link or element.
 */
export function trans(key: TranslationKey, values?: TransValues): string {
  const template = lookup(key);
  if (template === undefined) return key;

  return interpolate(template, values).replace(
    TAG_PATTERN,
    (
      _match,
      selfClosing: string | undefined,
      name: string | undefined,
      inner: string | undefined,
    ) => {
      const tag = (selfClosing ?? name)!;
      if (values && tag in values && !inner) return String(values[tag]);
      return inner ?? "";
    },
  );
}
