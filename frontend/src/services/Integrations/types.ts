import type { Platform, ProfileKind } from "@/services/Social/types";

// Social connection contract, mirrored by backend/app/schemas/integration.py. Creators and
// brands use the same endpoints; `profile_kind` on the start request says whose account it is.
// The frontend never builds a provider URL or sees a token:
//
//   POST   /integrations/{platform}/connections  -> SocialConnection (+ authorization_url for OAuth)
//   GET    /integrations/connections/{id}         -> SocialConnection (poll until DONE / FAILED)
//   POST   /integrations/connections/{id}/cancel  -> SocialConnection
//   DELETE /integrations/{platform}/{accountId}
//
//   POST   /integrations/{platform}/oauth/complete -> OAuthCompleteResponse
//
// Instagram and YouTube: the tab goes to the platform's sign-in page, which sends the user back
// to the connect dialog's own URL on the site they are using (`redirect_uri`, e.g.
// http://localhost:5173 locally or https://brandbridge-ai.com when published):
// /dashboard/setup/creator/accounts/connect/{platform}?code=…&state=… (brands too, until the
// backend accepts /dashboard/setup/brand/accounts/connect/{platform}). The dialog posts the code
// and state to /oauth/complete and the API reads the account in the background. Saving the
// profile with the connection id stores it.

export enum ConnectionMode {
  /** Sign in on the platform; numbers are verified. Instagram and YouTube. */
  OAuth = "OAUTH",
  /** Public lookup by handle; no sign-in, public numbers only. Bluesky. */
  PublicLookup = "PUBLIC_LOOKUP",
}

/** Where a connection is. The frontend shows one progress row per stage. */
export enum ConnectionStage {
  /** Waiting for the creator to approve in the platform window. */
  Authorizing = "AUTHORIZING",
  ReadingProfile = "READING_PROFILE",
  ReadingPosts = "READING_POSTS",
  Done = "DONE",
  Failed = "FAILED",
  Cancelled = "CANCELLED",
}

export interface StartConnectionRequest {
  handle: string;
  mode: ConnectionMode;
  /** Whose account this is; stored on social_accounts.profile_kind when the account is saved. */
  profile_kind: ProfileKind;
  /**
   * The signed-in user's creator or brand profile, `null` until the first save creates it.
   * The server checks it belongs to the user. (Replaces `creator_id`, which the server ignored.)
   */
  profile_id: string | null;
  /**
   * OAuth only: where the platform sends the user back after sign-in — the connect dialog's URL
   * on the current site. The server accepts it only for origins in its CORS_ORIGINS.
   */
  redirect_uri?: string;
}

/** What the dialog shows once the account is found. */
export interface ConnectionPreview {
  handle?: string | null;
  display_name?: string | null;
  profile_image_url?: string | null;
  followers?: number | null;
}

export interface SocialConnection {
  id: string;
  platform: Platform;
  mode: ConnectionMode;
  stage: ConnectionStage;
  /** Open this in a pop-up while `stage` is AUTHORIZING. Only set on the start response. */
  authorization_url: string | null;
  /** 0–100, reported by the server as it reads the account. */
  progress: number;
  /** A short line about the current step, e.g. "Reading YouTube Analytics". */
  message: string | null;
  posts_read: number;
  posts_total: number;
  error: string | null;
  preview: ConnectionPreview;
  /** Set once the connection was saved to the creator profile. */
  social_account_id: string | null;
}

/** What the platform sent back to the connect dialog's URL after sign-in. */
export interface OAuthCompleteRequest {
  state: string;
  code: string | null;
  error: string | null;
}

export interface OAuthCompleteResponse {
  connection_id: string;
  ok: boolean;
  message: string;
}
