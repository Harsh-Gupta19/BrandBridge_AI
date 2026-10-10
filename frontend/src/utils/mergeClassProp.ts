// Joins the class names of an element: a common class, the page's module class, a state class.
//
//   import common from "@/common.module.scss";
//   import styles from "./ReviewPage.module.scss";
//
//   <p className={mergeClassProp(common.hint, styles.saveNote, isError && styles.saveNoteError)} />
//
// Falsy entries are skipped, so conditions read naturally. Objects map class -> condition and
// arrays are flattened. Module classes are scoped by Vite, so no Tailwind-style merging is needed.

export type ClassProp =
  | string
  | number
  | null
  | undefined
  | false
  | ClassProp[]
  | Record<string, unknown>;

export function mergeClassProp(...classes: ClassProp[]): string {
  const out: string[] = [];
  const add = (value: ClassProp) => {
    if (!value && value !== 0) return;
    if (typeof value === "string" || typeof value === "number") {
      out.push(String(value));
    } else if (Array.isArray(value)) {
      value.forEach(add);
    } else if (typeof value === "object") {
      for (const [name, on] of Object.entries(value)) if (on) out.push(name);
    }
  };
  classes.forEach(add);
  return out.join(" ");
}
