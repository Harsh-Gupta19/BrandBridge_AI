import type {
  CreatorProfileFields,
  Platform,
  SocialAccount,
  SocialAccountWrite,
} from "@/services/Creators/types";

// Social connection contract. The frontend never builds a provider URL or sees a token:
//
//   POST /integrations/{platform}/connections  -> SocialConnection (authorization_url for OAuth)
//   GET  /integrations/connections/{id}         -> SocialConnection (poll until DONE / FAILED)
//   POST /integrations/{platform}/{accountId}/sync
//   DELETE /integrations/{platform}/{accountId}

export enum ConnectionMode {
  /** Sign in on the platform; numbers are verified. */
  OAuth = "OAUTH",
  /** Public lookup by handle; no sign-in, public numbers only. */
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
  /** Set once the creator profile exists, so the server can attach the account to it. */
  creator_id: string | null;
}

export interface SocialConnectionResult {
  /** Normalised account, numbers and recent posts, ready to save to the profile. */
  account: Omit<SocialAccountWrite, "connection_id">;
  /** Profile fields read from the account, used to pre-fill "Your profile". */
  profile_prefill: CreatorProfileFields;
}

export interface SocialConnection {
  id: string;
  platform: Platform;
  mode: ConnectionMode;
  stage: ConnectionStage;
  /** Open this in a pop-up while `stage` is AUTHORIZING. Null for public lookups. */
  authorization_url: string | null;
  posts_read: number;
  posts_total: number;
  error: string | null;
  result: SocialConnectionResult | null;
}

export type SyncResponse = SocialAccount;
