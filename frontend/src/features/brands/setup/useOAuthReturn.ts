import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import type { OAuthCompleteRequest } from "@/services/Integrations/types";
import type { Platform } from "@/services/Creators/types";

/**
 * What Instagram or YouTube sent back to a connect dialog's URL after sign-in
 * (…/accounts/connect/{platform}?code=…&state=…). Read once, then the URL is cleaned so a reload
 * doesn't replay the single-use code. It belongs to the platform in that URL only, and is used
 * once: a dialog opened later (or for another platform) starts fresh.
 */
export function useOAuthReturn(platformInUrl: Platform | undefined) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [pending, setPending] = useState<{
    platform: Platform;
    body: OAuthCompleteRequest;
  } | null>(() => {
    const state = searchParams.get("state");
    if (!state || !platformInUrl) return null;
    return {
      platform: platformInUrl,
      body: {
        state,
        code: searchParams.get("code"),
        error:
          searchParams.get("error_reason") ??
          searchParams.get("error") ??
          searchParams.get("error_description"),
      },
    };
  });

  const hasReturn = Boolean(pending);
  useEffect(() => {
    if (hasReturn) setSearchParams({}, { replace: true });
  }, [hasReturn, setSearchParams]);

  /** The sign-in result for this platform's dialog, if it is the one that came back. */
  const forPlatform = useCallback(
    (platform: Platform) => (pending?.platform === platform ? pending.body : null),
    [pending],
  );
  /** The dialog closed: the result has been used. */
  const consume = useCallback(() => setPending(null), []);

  return { forPlatform, consume };
}
