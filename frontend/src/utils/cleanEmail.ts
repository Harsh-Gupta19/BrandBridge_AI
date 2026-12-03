/** Zero-width and other invisible characters that come along when an address is copied from a
 * chat, a document or a table. They can't be seen or trimmed, and make a valid address fail. */
const INVISIBLE = /[\u00AD\u200B-\u200F\u202A-\u202E\u2060-\u2064\u2066-\u2069\uFEFF]/g;

export const cleanEmail = (value: string): string => value.replace(INVISIBLE, "");
