import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { trans } from "@/i18n";
import { integrationService } from "@/services/Integrations/integrationService";

import { forwardUrl, type OAuthReturn as OAuthReturnData } from "./readOAuthReturn";
import { completeOnce } from "./useSocialConnect";

import styles from "./OAuthReturn.module.scss";

/** The site the sign-in was started on, asked once per state (StrictMode runs effects twice). */
const lookups = new Map<string, Promise<string | null>>();

function returnToOnce(callback: OAuthReturnData) {
  let lookup = lookups.get(callback.body.state);
  if (!lookup) {
    lookup = integrationService
      .oauthReturnTo(new AbortController().signal, callback.platform, callback.body.state)
      .then(({ data }) => data.return_to)
      // An older API without the lookup, or none at all: finish here as before.
      .catch(() => null);
    lookups.set(callback.body.state, lookup);
  }
  return lookup;
}

/**
 * OAuth state authenticates this completion; dashboard login is not required. A sign-in started
 * on another site (e.g. local development returning through the published app) is forwarded
 * there first, so that site's backend reads and saves the account.
 */
export function OAuthReturn({ callback }: { callback: OAuthReturnData }) {
  const [status, setStatus] = useState<"waiting" | "forwarding" | "success" | "failed">("waiting");
  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    // Keep the code out of browser history. The captured callback survives StrictMode effects.
    window.history.replaceState(window.history.state, "", window.location.pathname);

    const finish = () =>
      completeOnce(callback.platform, callback.body).then(
        (result) => {
          if (!active) return;
          setStatus(result.ok ? "success" : "failed");
          try {
            window.opener?.postMessage(
              {
                source: "brandbridge",
                type: "social-connect",
                connectionId: result.connection_id,
                ok: result.ok,
              },
              window.location.origin,
            );
          } catch {
            // The original tab also polls; a severed opener must not prevent completion.
          }
          if (result.ok) timer = window.setTimeout(() => window.close(), 1500);
        },
        () => {
          if (active) setStatus("failed");
        },
      );

    void returnToOnce(callback).then((returnTo) => {
      if (!active) return;
      const forward = forwardUrl(callback, returnTo, window.location.origin);
      if (!forward) return finish();
      setStatus("forwarding");
      window.location.replace(forward);
    });
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [callback]);

  return (
    <main className={styles.root}>
      <section className={styles.card} role="status">
        <h1>{trans(`oauthReturn.${status}`)}</h1>
        <p>{trans("oauthReturn.returnToOriginal")}</p>
        {(status === "success" || status === "failed") && (
          <Button onClick={() => window.close()}>{trans("oauthReturn.close")}</Button>
        )}
      </section>
    </main>
  );
}
