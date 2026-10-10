import { isCancel } from "axios";
import { useCallback, useEffect, useRef, useState } from "react";

import { trans } from "@/i18n";
import { normalizeError } from "@/services/apiError";
import { creatorService } from "@/services/Creators/creatorService";
import {
  type CreatorProfile,
  type CreatorProfileWrite,
  CreatorSetupStep,
  type Platform,
  type SocialAccountWrite,
} from "@/services/Creators/types";
import { integrationService } from "@/services/Integrations/integrationService";
import {
  ConnectionMode,
  ConnectionStage,
  type SocialConnection,
} from "@/services/Integrations/types";

import { platformName } from "./catalog";

/** Where the connect dialog is. Drives which view it shows. */
export enum ConnectPhase {
  Idle = "IDLE",
  /** Waiting on the platform: approval, numbers, posts. */
  Connecting = "CONNECTING",
  /** Platform done; writing the account to the creator profile. */
  Saving = "SAVING",
  Done = "DONE",
  Failed = "FAILED",
  Cancelled = "CANCELLED",
}

export interface ConnectState {
  phase: ConnectPhase;
  stage: ConnectionStage | null;
  postsRead: number;
  postsTotal: number;
  error: string | null;
  account: SocialAccountWrite | null;
}

const idle: ConnectState = {
  phase: ConnectPhase.Idle,
  stage: null,
  postsRead: 0,
  postsTotal: 0,
  error: null,
  account: null,
};

const POLL_MS = 700;

const finished = (stage: ConnectionStage) =>
  stage === ConnectionStage.Done ||
  stage === ConnectionStage.Failed ||
  stage === ConnectionStage.Cancelled;

function wait(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = window.setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        window.clearTimeout(timer);
        reject(new DOMException("Aborted", "AbortError"));
      },
      { once: true },
    );
  });
}

/** 0–100 for the progress bar. */
export function connectPercent(state: ConnectState) {
  if (state.phase === ConnectPhase.Done) return 100;
  if (state.phase === ConnectPhase.Saving) return 95;
  switch (state.stage) {
    case ConnectionStage.Authorizing:
      return 8;
    case ConnectionStage.ReadingProfile:
      return 25;
    case ConnectionStage.ReadingPosts:
      return 25 + Math.round((65 * state.postsRead) / Math.max(state.postsTotal, 1));
    default:
      return 0;
  }
}

interface UseSocialConnectOptions {
  platform: Platform;
  profile: CreatorProfile | null;
  /** Called with the saved profile once the account is on it. */
  onSaved: (profile: CreatorProfile) => void;
}

/**
 * Connects one platform end to end: start the connection, send the creator to the platform's
 * sign-in window when there is one, poll until the account and posts are read, then save them
 * to the profile — POST /creators the first time, PUT /creators/{id} after that.
 */
export function useSocialConnect({ platform, profile, onSaved }: UseSocialConnectOptions) {
  const [state, setState] = useState<ConnectState>(idle);
  const controllerRef = useRef<AbortController>();
  const popupRef = useRef<Window | null>(null);
  const onSavedRef = useRef(onSaved);
  onSavedRef.current = onSaved;

  const stop = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = undefined;
    popupRef.current?.close();
    popupRef.current = null;
  }, []);

  useEffect(() => stop, [stop]);

  const start = useCallback(
    async (handle: string, mode: ConnectionMode) => {
      stop();
      const controller = new AbortController();
      controllerRef.current = controller;
      const { signal } = controller;
      const name = platformName(platform);

      setState({
        ...idle,
        phase: ConnectPhase.Connecting,
        stage:
          mode === ConnectionMode.OAuth
            ? ConnectionStage.Authorizing
            : ConnectionStage.ReadingProfile,
      });

      const track = (connection: SocialConnection) =>
        setState((current) => ({
          ...current,
          stage: connection.stage,
          postsRead: connection.posts_read,
          postsTotal: connection.posts_total,
        }));

      try {
        let { data: connection } = await integrationService.startConnection(signal, platform, {
          handle: handle.replace(/^@/, ""),
          mode,
          creator_id: profile?.id ?? null,
        });

        if (connection.authorization_url) {
          popupRef.current = window.open(
            connection.authorization_url,
            "brandbridge-connect",
            "popup,width=520,height=720",
          );
          if (!popupRef.current) {
            setState({
              ...idle,
              phase: ConnectPhase.Failed,
              error: trans("creatorSetup.connect.dialog.popupBlocked", { platform: name }),
            });
            return;
          }
        }

        while (!finished(connection.stage)) {
          track(connection);
          await wait(POLL_MS, signal);
          const popupClosed = popupRef.current?.closed ?? false;
          ({ data: connection } = await integrationService.getConnection(signal, connection.id));
          // The window closed and the platform never confirmed: the creator backed out.
          if (popupClosed && connection.stage === ConnectionStage.Authorizing) {
            popupRef.current = null;
            setState({ ...idle, phase: ConnectPhase.Cancelled });
            return;
          }
        }
        popupRef.current?.close();
        popupRef.current = null;

        if (connection.stage === ConnectionStage.Cancelled) {
          setState({ ...idle, phase: ConnectPhase.Cancelled });
          return;
        }
        if (connection.stage !== ConnectionStage.Done || !connection.result) {
          setState({
            ...idle,
            phase: ConnectPhase.Failed,
            error: connection.error ?? trans("errors.unknown.message"),
          });
          return;
        }

        track(connection);
        setState((current) => ({ ...current, phase: ConnectPhase.Saving }));

        const account: SocialAccountWrite = {
          ...connection.result.account,
          connection_id: connection.id,
        };
        const body: CreatorProfileWrite = {
          setup_step: CreatorSetupStep.ConnectAccounts,
          social_accounts: [account],
          // First account: the profile is created from what the platform told us.
          ...(profile ? {} : { profile: connection.result.profile_prefill }),
        };
        const { data: saved } = profile
          ? await creatorService.update(signal, profile.id, body)
          : await creatorService.create(signal, body);

        setState((current) => ({ ...current, phase: ConnectPhase.Done, account }));
        onSavedRef.current(saved);
      } catch (error) {
        if (signal.aborted || isCancel(error)) return;
        setState({ ...idle, phase: ConnectPhase.Failed, error: normalizeError(error).message });
      } finally {
        if (controllerRef.current === controller) controllerRef.current = undefined;
      }
    },
    [platform, profile, stop],
  );

  const reset = useCallback(() => {
    stop();
    setState(idle);
  }, [stop]);

  return { state, start, reset };
}
