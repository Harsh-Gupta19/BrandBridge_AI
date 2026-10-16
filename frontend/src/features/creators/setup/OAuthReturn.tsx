import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { trans } from "@/i18n";

import type { OAuthReturn as OAuthReturnData } from "./readOAuthReturn";
import { completeOnce } from "./useSocialConnect";

import styles from "./OAuthReturn.module.scss";

/** OAuth state authenticates this completion; dashboard login is not required. */
export function OAuthReturn({ callback }: { callback: OAuthReturnData }) {
  const [status, setStatus] = useState<"waiting" | "success" | "failed">("waiting");
  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    // Keep the code out of browser history. The captured callback survives StrictMode effects.
    window.history.replaceState(window.history.state, "", window.location.pathname);
    void completeOnce(callback.platform, callback.body).then(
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
        {status !== "waiting" && (
          <Button onClick={() => window.close()}>{trans("oauthReturn.close")}</Button>
        )}
      </section>
    </main>
  );
}
