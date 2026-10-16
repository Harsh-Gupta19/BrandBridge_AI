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
