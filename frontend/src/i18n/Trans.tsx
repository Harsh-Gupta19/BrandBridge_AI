import { Fragment, type ReactNode } from "react";

import { TAG_PATTERN, type TranslationKey, interpolate, lookup } from "./translate";

type RichValue = string | number | ReactNode | ((inner: ReactNode) => ReactNode);

type TransProps = {
  /** Translation key, e.g. "auth.login.noAccount". */
  k: TranslationKey;
  /**
   * - `$name` placeholders take strings or numbers.
   * - `<tag>inner</tag>` takes a function that wraps the inner text: `link: (text) => <Link to={…}>{text}</Link>`.
   * - `<tag/>` or `<tag></tag>` takes any node: `user: <strong>Priya</strong>`.
   */
  values?: Record<string, RichValue>;
};

// Renders a translation that contains tags as real React elements.
export function Trans({ k, values = {} }: TransProps) {
  const template = lookup(k);
  if (template === undefined) return <>{k}</>;

  const primitives = Object.fromEntries(
    Object.entries(values).filter(
      (entry): entry is [string, string | number] =>
        typeof entry[1] === "string" || typeof entry[1] === "number",
    ),
  );
  const text = interpolate(template, primitives);

  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const match of text.matchAll(TAG_PATTERN)) {
    const [whole, selfClosing, name, inner] = match;
    const index = match.index ?? 0;
    if (index > cursor) parts.push(text.slice(cursor, index));

    const tag = selfClosing ?? name;
    const value = values[tag];
    if (typeof value === "function") parts.push(value(inner ?? ""));
    else if (value !== undefined && !inner) parts.push(value);
    else parts.push(inner ?? "");

    cursor = index + whole.length;
  }
  if (cursor < text.length) parts.push(text.slice(cursor));

  return (
    <>
      {parts.map((part, i) => (
        <Fragment key={i}>{part}</Fragment>
      ))}
    </>
  );
}
