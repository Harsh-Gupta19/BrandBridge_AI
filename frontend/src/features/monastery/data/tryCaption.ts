import type { ExampleTrace } from "./types";

// Same path as the dev-only proxy in vite.monastery.config.ts (→ 127.0.0.1:8790).
const ROUTE = "/__monastery_try";
export const MAX_CAPTION = 5000;
export const TRY_COMMAND = "npm run monastery:try";

/** Three synthetic captions (D105; the first is the "Follow one caption" example, D192). */
export const TRY_EXAMPLES: {
  id: string;
  platform: "instagram" | "youtube";
  caption: string;
  hashtags?: string[];
}[] = [
  {
    id: "ghatkopar",
    platform: "youtube",
    caption:
      "Mumbai street food tour in Ghatkopar khau galli 🍢🍢🍢 Aaj hum try kar rahe hain 7 famous stalls — pav bhaji, Chinese bhel, cheese dosa aur ek secret kulfi spot! Honest review, stalls ne kuch pay nahi kiya. This video is sponsored by @fizzybrewco, a digestive drink brand — thank you for supporting the channel!\n0:00 Intro\n1:20 Pav bhaji\n4:05 Chinese bhel\n7:30 Kulfi\nMy camera gear: https://amzn.to/3xYzAbC (affiliate links)\nSubscribe karo aur bell icon dabao for weekly food walks!\n#mumbaistreetfood #streetfood #foodvlog #ad #viral #ghatkopar",
  },
  {
    id: "wt01",
    platform: "instagram",
    caption:
      "Monsoon skincare routine that actually works for oily skin 🌧️ thanks @glowlab_in for the kit!\n.\n.\n#ad #skincareroutine #oilyskin #monsoonskincare #reels #explorepage #instagood",
    hashtags: [
      "ad",
      "skincareroutine",
      "oilyskin",
      "monsoonskincare",
      "reels",
      "explorepage",
      "instagood",
    ],
  },
  {
    id: "wt04",
    platform: "instagram",
    caption:
      "Aaj ghar pe banaya #pavbhaji bilkul Mumbai street style 😋 recipe chahiye toh comment karo!\n#mumbaifood #streetfood #foodie #instafood",
    hashtags: ["pavbhaji", "mumbaifood", "streetfood", "foodie", "instafood"],
  },
];

export type TryResult =
  | { kind: "ok"; trace: ExampleTrace }
  | { kind: "offline" }
  | { kind: "invalid"; fields: string[] }
  | { kind: "failed" };

/** "Try a caption": only under the Monastery dev server; nothing is stored in the browser. */
export async function predictCaption(
  body: { caption: string; platform: "instagram" | "youtube"; hashtags?: string[] },
  signal?: AbortSignal,
): Promise<TryResult> {
  if (!import.meta.env.DEV || typeof fetch === "undefined") return { kind: "offline" };
  try {
    const res = await fetch(`${ROUTE}/predict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      signal,
    });
    if (res.ok) return { kind: "ok", trace: (await res.json()) as ExampleTrace };
    if (res.status === 422) {
      const j = (await res.json().catch(() => ({}))) as { fields?: string[] };
      return { kind: "invalid", fields: j.fields ?? [] };
    }
    // The dev proxy answers 502 / 504 (or 500 with an empty body) when the server is not running.
    if (res.status >= 502 || !res.headers.get("content-type")?.includes("json"))
      return { kind: "offline" };
    return { kind: "failed" };
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    return { kind: "offline" };
  }
}

/** "food, #travel  reels" → ["food", "travel", "reels"]. */
export function parseHashtags(text: string): string[] | undefined {
  const tags = text
    .split(/[\s,]+/)
    .map((t) => t.replace(/^#/, "").trim())
    .filter(Boolean);
  return tags.length ? tags : undefined;
}
