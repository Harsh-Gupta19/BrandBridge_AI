import type { PrivatePack } from "./types";

// Same path as the dev-only route in vite.monastery.config.ts.
const ROUTE = "/__monastery_private/examples_pack_v1.json";

/**
 * The real-caption pack (D186), only under `npm run monastery`: a build never asks for it, and
 * the dev server is the only thing that serves it. Missing pack or any failure → null.
 */
export async function loadPrivatePack(signal?: AbortSignal): Promise<PrivatePack | null> {
  if (!import.meta.env.DEV || typeof fetch === "undefined") return null;
  try {
    const res = await fetch(ROUTE, { signal, cache: "no-store" });
    if (!res.ok) return null;
    const pack = (await res.json()) as PrivatePack;
    return pack?.private === true ? pack : null;
  } catch {
    return null;
  }
}
