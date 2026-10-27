import { paths } from "@/app/paths";
import { Platform } from "@/services/Creators/types";
import type { OAuthCompleteRequest } from "@/services/Integrations/types";

export function readOAuthReturn(location: Pick<Location, "pathname" | "search">) {
  const platform = [Platform.YouTube, Platform.Instagram].find(
    (item) => location.pathname === paths.dashboard.creatorSetup.connect(item),
  );
  const params = new URLSearchParams(location.search);
  const state = params.get("state");
  const code = params.get("code");
  const error =
    params.get("error_reason") ?? params.get("error") ?? params.get("error_description");
  if (!platform || !state || (!code && !error)) return null;
  return { platform, body: { state, code, error } satisfies OAuthCompleteRequest };
}

export type OAuthReturn = NonNullable<ReturnType<typeof readOAuthReturn>>;

/**
 * Where to send this sign-in when it was started on another site, or null to finish it here.
 * The platform may send every sign-in back to one registered page (the published app); one
 * started on http://localhost:5173 is forwarded there so the local backend reads and saves it.
 * Only another site's creator or brand connect dialog for the same platform is accepted (a
 * brand sign-in pinned to the published redirect comes back through the creator page too).
 */
export function forwardUrl(
  callback: OAuthReturn,
  returnTo: string | null | undefined,
  currentOrigin: string,
) {
  if (!returnTo) return null;
  let target: URL;
  try {
    target = new URL(returnTo);
  } catch {
    return null;
  }
  if (
    !["http:", "https:"].includes(target.protocol) ||
    target.origin === currentOrigin ||
    ![
      paths.dashboard.creatorSetup.connect(callback.platform),
      paths.dashboard.brandSetup.connect(callback.platform),
    ].includes(target.pathname)
  ) {
    return null;
  }
  const query = new URLSearchParams({ state: callback.body.state });
  if (callback.body.code) query.set("code", callback.body.code);
  if (callback.body.error) query.set("error", callback.body.error);
  return `${target.origin}${target.pathname}?${query}`;
}
