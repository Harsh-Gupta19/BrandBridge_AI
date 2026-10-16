import { isCancel } from "axios";
import { useCallback, useEffect, useRef, useState } from "react";

import { paths } from "@/app/paths";
import { trans } from "@/i18n";
import { normalizeError } from "@/services/apiError";
import { creatorService } from "@/services/Creators/creatorService";
import {
  type CreatorProfile,
  type CreatorProfileWrite,
  CreatorSetupStep,
  type Platform,
} from "@/services/Creators/types";
import { integrationService } from "@/services/Integrations/integrationService";
import {
  ConnectionMode,
  type ConnectionPreview,
  ConnectionStage,
  type OAuthCompleteRequest,
  type OAuthCompleteResponse,
  ProfileKind,
  type SocialConnection,
} from "@/services/Integrations/types";

/** Where the connect dialog is. Drives which view it shows. */
export enum ConnectPhase {
  Idle = "IDLE",
  /** Leaving this tab for the platform's sign-in page (only when a new tab was blocked). */
  Redirecting = "REDIRECTING",
  /** This is the sign-in tab: it handed the code to the API; the original tab carries on. */
  HandedBack = "HANDED_BACK",
  /** Waiting on the platform: approval, numbers, posts. */
  Connecting = "CONNECTING",
  /** Platform done; saving the account, its numbers and posts to the creator profile. */
  Saving = "SAVING",
  Done = "DONE",
  Failed = "FAILED",
  Cancelled = "CANCELLED",
}

export interface ConnectState {
  phase: ConnectPhase;
  stage: ConnectionStage | null;
  /** 0–100 as reported by the server. */
  progress: number;
  /** The server's line for the current step, e.g. "Reading YouTube Analytics". */
  message: string | null;
  postsRead: number;
  postsTotal: number;
  error: string | null;
  preview: ConnectionPreview | null;
  /** The platform's sign-in page, open in another tab, so it can be brought back. */
  signInUrl: string | null;
}

const idle: ConnectState = {
  phase: ConnectPhase.Idle,
  stage: null,
  progress: 0,
  message: null,
  postsRead: 0,
  postsTotal: 0,
  error: null,
  preview: null,
  signInUrl: null,
};

const POLL_MS = 1000;

/** Sent by a sign-in tab to the BrandBridge tab that opened it, when sign-in is done. */
export interface SignInDoneMessage {
  source: "brandbridge";
  type: "social-connect";
  connectionId: string;
  ok: boolean;
}

function isSignInDone(data: unknown): data is SignInDoneMessage {
  return (
    typeof data === "object" &&
    data !== null &&
    (data as SignInDoneMessage).source === "brandbridge" &&
    (data as SignInDoneMessage).type === "social-connect"
  );
}

const finished = (stage: ConnectionStage) =>
  stage === ConnectionStage.Done ||
  stage === ConnectionStage.Failed ||
  stage === ConnectionStage.Cancelled;

// The OAuth state is single use. React's development StrictMode runs effects twice, so the
// completion request is remembered per state and both runs share it.
const completions = new Map<string, Promise<OAuthCompleteResponse>>();

export function completeOnce(platform: Platform, body: OAuthCompleteRequest) {
  let request = completions.get(body.state);
  if (!request) {
    request = integrationService
      .completeOAuth(new AbortController().signal, platform, body)
      .then((response) => response.data);
    completions.set(body.state, request);
  }
  return request;
}

/**
 * Where the platform sends the creator back after sign-in: this dialog's URL on the site in use,
 * so a local run comes back to localhost and the published app to its own domain. Register each
 * one with Google / Meta exactly as built here.
 */
export function oauthRedirectUri(platform: Platform, origin = window.location.origin) {
  return new URL(paths.dashboard.creatorSetup.connect(platform), origin).toString();
}

/** Brand setup (D01): brands come back to their own connect dialog, …/setup/brand/accounts/connect/… */
export function brandOAuthRedirectUri(platform: Platform, origin = window.location.origin) {
  return new URL(paths.dashboard.brandSetup.connect(platform), origin).toString();
}

/** 0–100 for the progress bar. The last stretch is saving to the profile. */
export function connectPercent(state: ConnectState) {
  if (state.phase === ConnectPhase.Done) return 100;
  if (state.phase === ConnectPhase.Saving) return 95;
  return Math.max(4, Math.round(state.progress * 0.9));
}

interface UseSocialConnectOptions {
  platform: Platform;
  profile: CreatorProfile | null;
  /** Called with the saved profile once the account is on it. */
  onSaved: (profile: CreatorProfile) => void;
  /** Brand setup (D01) reuses this hook; creators leave it out. See `BrandConnect`. */
  brand?: BrandConnect;
}

/**
 * Connecting an account for a brand profile instead of the creator profile: the connection is
 * started with `profile_kind: BRAND`, sign-in returns to the brand connect dialog, and `save`
 * stores the finished connection on the brand profile (`profile` / `onSaved` are then unused).
 */
export interface BrandConnect {
  /** The brand profile, `null` until its first save creates it. */
  profileId: string | null;
  save: (signal: AbortSignal, connectionId: string) => Promise<unknown>;
  onSaved: (profile: unknown) => void;
}

/**
 * Connects one platform end to end.
 *
 * - Bluesky (public lookup): start the connection, poll while the server reads the account,
 *   then save it to the profile.
 * - Instagram and YouTube (OAuth): start the connection and open the platform's sign-in page in
 *   a new tab. This tab keeps the dialog open and polls. The platform sends the sign-in tab back
 *   to this dialog's URL on the same site (`oauthRedirectUri`,
 *   …/accounts/connect/{platform}?code=…&state=…), where `resume` hands the code to the API and
 *   the tab closes. If the browser blocks the new tab, this tab goes to the platform instead
 *   and `resume` carries on here when it comes back.
 *
 * Saving is POST /creators the first time, PUT /creators/{id} after that.
 */
export function useSocialConnect({ platform, profile, onSaved, brand }: UseSocialConnectOptions) {
  const [state, setState] = useState<ConnectState>(idle);
  const controllerRef = useRef<AbortController>();
  const connectionIdRef = useRef<string | null>(null);
  const tabRef = useRef<Window | null>(null);
  const wakeRef = useRef<(() => void) | null>(null);
  const onSavedRef = useRef(onSaved);
  onSavedRef.current = onSaved;
  const profileRef = useRef(profile);
  profileRef.current = profile;
  const brandRef = useRef(brand);
  brandRef.current = brand;

  const stop = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = undefined;
  }, []);

  useEffect(() => stop, [stop]);

  // The sign-in tab says it's done: check now instead of on the next poll.
  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (isSignInDone(event.data) && event.data.connectionId === connectionIdRef.current) {
        wakeRef.current?.();
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  const wait = useCallback(
    (ms: number, signal: AbortSignal) =>
      new Promise<void>((resolve, reject) => {
        const done = () => {
          window.clearTimeout(timer);
          wakeRef.current = null;
          resolve();
        };
        const timer = window.setTimeout(done, ms);
        wakeRef.current = done;
        signal.addEventListener(
          "abort",
          () => {
            window.clearTimeout(timer);
            reject(new DOMException("Aborted", "AbortError"));
          },
          { once: true },
        );
      }),
    [],
  );

  const begin = useCallback(() => {
    stop();
    const controller = new AbortController();
    controllerRef.current = controller;
    return controller;
  }, [stop]);

  const fail = useCallback((error: unknown, signal: AbortSignal) => {
    if (signal.aborted || isCancel(error)) return;
    tabRef.current?.close();
    tabRef.current = null;
    setState((current) => ({
      ...current,
      phase: ConnectPhase.Failed,
      error: normalizeError(error).message,
    }));
  }, []);

  /**
   * Open the sign-in tab now, inside the click that asked for it. Browsers block tabs opened
   * later (after waiting for the API), so it starts empty and gets the platform's address
   * once the API returns it.
   */
  const openTab = useCallback(() => {
    if (tabRef.current && !tabRef.current.closed) return;
    tabRef.current = window.open("about:blank", "_blank");
  }, []);

  /** Poll a running connection until it ends, then save it to the profile. */
  const follow = useCallback(
    async (first: SocialConnection, signal: AbortSignal) => {
      let connection = first;
      connectionIdRef.current = connection.id;
      const track = (next: SocialConnection) =>
        setState((current) => ({
          ...current,
          stage: next.stage,
          progress: next.progress,
          message: next.message,
          postsRead: next.posts_read,
          postsTotal: next.posts_total,
          preview: next.preview,
        }));

      while (!finished(connection.stage)) {
        track(connection);
        await wait(POLL_MS, signal);
        ({ data: connection } = await integrationService.getConnection(signal, connection.id));
      }
      track(connection);
      tabRef.current = null;

      if (connection.stage !== ConnectionStage.Done) {
        setState((current) => ({
          ...current,
          phase:
            connection.stage === ConnectionStage.Cancelled
              ? ConnectPhase.Cancelled
              : ConnectPhase.Failed,
          error: connection.error ?? trans("errors.unknown.message"),
        }));
        return;
      }

      setState((current) => ({ ...current, phase: ConnectPhase.Saving }));
      // Brand setup: the brand profile stores the account (its profile and followers only).
      const forBrand = brandRef.current;
      if (forBrand) {
        const savedBrand = await forBrand.save(signal, connection.id);
        setState((latest) => ({ ...latest, phase: ConnectPhase.Done }));
        forBrand.onSaved(savedBrand);
        return;
      }
      // The server saves the account, its numbers and its posts from what it read itself.
      const body: CreatorProfileWrite = {
        setup_step: CreatorSetupStep.ConnectAccounts,
        social_accounts: [{ connection_id: connection.id }],
      };
      const current = profileRef.current;
      const { data: saved } = current
        ? await creatorService.update(signal, current.id, body)
        : await creatorService.create(signal, body);

      setState((latest) => ({ ...latest, phase: ConnectPhase.Done }));
      onSavedRef.current(saved);
    },
    [wait],
  );

  const start = useCallback(
    async (handle: string, mode: ConnectionMode) => {
      const controller = begin();
      const { signal } = controller;
      setState({
        ...idle,
        phase: ConnectPhase.Connecting,
        stage:
          mode === ConnectionMode.OAuth
            ? ConnectionStage.Authorizing
            : ConnectionStage.ReadingProfile,
      });
      try {
        const { data: connection } = await integrationService.startConnection(signal, platform, {
          handle: handle.trim().replace(/^@/, ""),
          mode,
          creator_id: profileRef.current?.id ?? null,
          ...(mode === ConnectionMode.OAuth && { redirect_uri: oauthRedirectUri(platform) }),
          // Brand setup: connect for the brand profile and come back to the brand dialog.
          ...(brandRef.current && {
            profile_kind: ProfileKind.Brand,
            profile_id: brandRef.current.profileId,
            ...(mode === ConnectionMode.OAuth && { redirect_uri: brandOAuthRedirectUri(platform) }),
          }),
        });
        const url = connection.authorization_url;
        if (url) {
          const tab = tabRef.current;
          if (tab && !tab.closed) {
            tab.location.href = url;
            setState((current) => ({ ...current, signInUrl: url }));
          } else {
            // The browser blocked the new tab: sign in here instead and come back.
            setState((current) => ({ ...current, phase: ConnectPhase.Redirecting }));
            window.location.assign(url);
            return;
          }
        } else {
          // Nothing to sign in to (public lookup): drop a tab opened for it.
          tabRef.current?.close();
          tabRef.current = null;
        }
        await follow(connection, signal);
      } catch (error) {
        fail(error, signal);
      }
    },
    [begin, fail, follow, platform],
  );

  /**
   * Back from the platform's sign-in page, on this dialog's URL. In the sign-in tab (opened by
   * BrandBridge) only finish the sign-in and close; the original tab follows the reading.
   * Otherwise finish here and follow the reading in this tab.
   */
  const resume = useCallback(
    async (callback: OAuthCompleteRequest) => {
      const controller = begin();
      const { signal } = controller;
      const signInTab = Boolean(window.opener);
      setState({ ...idle, phase: ConnectPhase.Connecting, stage: ConnectionStage.Authorizing });
      try {
        const result = await completeOnce(platform, callback);
        connectionIdRef.current = result.connection_id;
        if (signal.aborted) return;
        if (signInTab) {
          const message: SignInDoneMessage = {
            source: "brandbridge",
            type: "social-connect",
            connectionId: result.connection_id,
            ok: result.ok,
          };
          window.opener?.postMessage(message, window.location.origin);
          setState({
            ...idle,
            phase: result.ok ? ConnectPhase.HandedBack : ConnectPhase.Failed,
            error: result.ok ? null : result.message,
          });
          if (result.ok) window.setTimeout(() => window.close(), 1500);
          return;
        }
        const { data: connection } = await integrationService.getConnection(
          signal,
          result.connection_id,
        );
        if (!result.ok) {
          setState({
            ...idle,
            phase:
              connection.stage === ConnectionStage.Cancelled
                ? ConnectPhase.Cancelled
                : ConnectPhase.Failed,
            error: result.message,
          });
          return;
        }
        await follow(connection, signal);
      } catch (error) {
        fail(error, signal);
      }
    },
    [begin, fail, follow, platform],
  );

  /** Bring the sign-in tab back, e.g. after the creator closed it by mistake. */
  const reopenTab = useCallback(() => {
    if (state.signInUrl) tabRef.current = window.open(state.signInUrl, "_blank");
  }, [state.signInUrl]);

  /** Stop and forget. Tells the server when a connection was still running. */
  const reset = useCallback(() => {
    const connectionId = connectionIdRef.current;
    const running = state.phase === ConnectPhase.Connecting;
    stop();
    tabRef.current = null;
    connectionIdRef.current = null;
    if (connectionId && running) {
      void integrationService
        .cancelConnection(new AbortController().signal, connectionId)
        .catch(() => {});
    }
    setState(idle);
  }, [state.phase, stop]);

  return { state, start, resume, reset, openTab, reopenTab };
}
