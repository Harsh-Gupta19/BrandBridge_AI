import {
  ConnectionMode,
  ConnectionStage,
  type SocialConnection,
  type StartConnectionRequest,
} from "@/services/Integrations/types";
import {
  DataProvenance,
  Platform,
  ProfileKind,
  type SocialAccount,
  type SocialMetrics,
  SocialAccountStatus,
} from "@/services/Social/types";

// In-browser stand-in for /integrations/*, shared by the creator and brand mocks. A connection
// moves through its stages on a timer, like the backend worker: a creator's account is read with
// its recent posts; a brand's only for its profile and follower count (no content sync).

export const now = () => new Date().toISOString();
export const newId = () => crypto.randomUUID();

/** Thrown for a write the real API answers with 409 (e.g. an unfinished connection). */
export class MockConflict extends Error {}

export function nameFromHandle(handle: string) {
  return handle
    .replace(/^@/, "")
    .split(/[._-]+/)
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(" ");
}

export interface MockConnection {
  id: string;
  platform: Platform;
  mode: ConnectionMode;
  profileKind: ProfileKind;
  handle: string;
  startedAt: number;
  cancelled: boolean;
}

const connections = new Map<string, MockConnection>();

const STAGE_TIMES = { authorize: 1500, profile: 1200, posts: 4500 };
export const POSTS_PER_CONNECTION = 30;

export function startConnection(
  platform: Platform,
  body: StartConnectionRequest,
  { finished = false }: { finished?: boolean } = {},
): SocialConnection {
  const connection: MockConnection = {
    id: newId(),
    platform,
    mode: body.mode,
    profileKind: body.profile_kind ?? ProfileKind.Creator,
    handle:
      body.handle.replace(/^@/, "") ||
      (body.profile_kind === ProfileKind.Brand ? "aurumfoods" : "priya.nair"),
    // A seeded connection (mocks/brandSeeds.ts) has already finished reading.
    startedAt: finished ? Date.now() - 60_000 : Date.now(),
    cancelled: false,
  };
  connections.set(connection.id, connection);
  return describeConnection(connection);
}

export function getConnection(connectionId: string): SocialConnection | null {
  const connection = connections.get(connectionId);
  return connection ? describeConnection(connection) : null;
}

export function cancelConnection(connectionId: string): SocialConnection | null {
  const connection = connections.get(connectionId);
  if (!connection) return null;
  connection.cancelled = true;
  return describeConnection(connection);
}

// Real connections read by the backend (VITE_API_MOCKS=brands): the brand mock saves them from
// the server's preview — real handle, name, picture and followers.
const external = new Map<string, SocialConnection>();

export function registerExternalConnection(connection: SocialConnection) {
  external.set(connection.id, connection);
}

export function externalConnection(connectionId: string): SocialConnection | undefined {
  return external.get(connectionId);
}

export function isKnownConnection(connectionId: string) {
  return connections.has(connectionId) || external.has(connectionId);
}

/** A connection that finished reading, ready to save; 409 otherwise. */
export function finishedConnection(connectionId: string): MockConnection {
  const connection = connections.get(connectionId);
  if (!connection || describeConnection(connection).stage !== ConnectionStage.Done) {
    throw new MockConflict(
      "This account hasn't finished connecting yet. Wait for it, or connect again.",
    );
  }
  return connection;
}

export function describeConnection(connection: MockConnection): SocialConnection {
  const readsPosts = connection.profileKind === ProfileKind.Creator;
  const authorize = connection.mode === ConnectionMode.OAuth ? STAGE_TIMES.authorize : 0;
  const elapsed = Date.now() - connection.startedAt;
  const postsStart = authorize + STAGE_TIMES.profile;
  const doneAt = postsStart + (readsPosts ? STAGE_TIMES.posts : 0);
  const postsTotal = readsPosts ? POSTS_PER_CONNECTION : 0;

  const stage = connection.cancelled
    ? ConnectionStage.Cancelled
    : elapsed < authorize
      ? ConnectionStage.Authorizing
      : elapsed < postsStart
        ? ConnectionStage.ReadingProfile
        : elapsed < doneAt
          ? ConnectionStage.ReadingPosts
          : ConnectionStage.Done;

  const postsRead =
    stage === ConnectionStage.Done
      ? postsTotal
      : stage === ConnectionStage.ReadingPosts
        ? Math.floor(((elapsed - postsStart) / STAGE_TIMES.posts) * postsTotal)
        : 0;
  const profileProgress = readsPosts
    ? 20
    : Math.min(90, 20 + Math.round((70 * Math.max(0, elapsed - authorize)) / STAGE_TIMES.profile));
  const progress = {
    [ConnectionStage.Authorizing]: 5,
    [ConnectionStage.ReadingProfile]: profileProgress,
    [ConnectionStage.ReadingPosts]: 30 + Math.round((65 * postsRead) / Math.max(postsTotal, 1)),
    [ConnectionStage.Done]: 100,
    [ConnectionStage.Failed]: 0,
    [ConnectionStage.Cancelled]: 0,
  }[stage];
  const data = platformData(connection);

  return {
    id: connection.id,
    platform: connection.platform,
    mode: connection.mode,
    stage,
    // A real OAuth start returns the provider URL; the mock approves on its own.
    authorization_url: null,
    progress,
    message:
      stage === ConnectionStage.ReadingPosts
        ? "Reading your recent posts"
        : stage === ConnectionStage.ReadingProfile && !readsPosts
          ? "Reading name, bio, picture and follower count"
          : null,
    posts_read: postsRead,
    posts_total: postsTotal,
    error: connection.cancelled ? "Connection cancelled." : null,
    preview:
      stage === ConnectionStage.Authorizing
        ? { handle: connection.handle }
        : {
            handle: connection.handle,
            display_name: data.display_name,
            followers: data.metrics.followers,
          },
    social_account_id: null,
  };
}

interface PlatformData {
  display_name: string;
  account_type: string | null;
  profile_url: string;
  /** What a profile read returns besides numbers: used to pre-fill brand profiles. */
  bio: string;
  website: string | null;
  country: string | null;
  metrics: SocialMetrics;
}

export function platformData(connection: MockConnection): PlatformData {
  const capturedAt = now();
  const handle = connection.handle;
  const brand = connection.profileKind === ProfileKind.Brand;
  const name = nameFromHandle(handle);
  const brandBio =
    "Millet-first Indian snacks 🌾 Ragi, jowar and bajra. No palm oil, no maida.";
  const metrics = (values: Partial<SocialMetrics>): SocialMetrics => ({
    followers: null,
    median_views: null,
    average_views: null,
    average_likes: null,
    average_comments: null,
    engagement_rate: null,
    posts_last_30_days: null,
    sample_size: brand ? null : POSTS_PER_CONNECTION,
    total_content: null,
    captured_at: capturedAt,
    ...values,
  });

  switch (connection.platform) {
    case Platform.Instagram:
      return {
        display_name: name,
        account_type: "BUSINESS",
        profile_url: `https://instagram.com/${handle}`,
        bio: brand ? brandBio : "Nutritionist turned recipe creator.",
        website: brand ? `${handle.replace(/[^a-z0-9]/gi, "").toLowerCase()}.in` : null,
        country: null,
        metrics: brand
          ? metrics({ followers: 18200 })
          : metrics({
              followers: 84200,
              median_views: 28400,
              average_views: 41830,
              average_likes: 2210,
              average_comments: 96,
              engagement_rate: 0.047,
              posts_last_30_days: 14,
              total_content: 412,
            }),
      };
    case Platform.YouTube:
      return {
        display_name: brand ? name : `${name} Kitchen`,
        account_type: null,
        profile_url: `https://youtube.com/@${handle}`,
        bio: brand ? "Snacks made from millets, the way your nani would." : "Recipes under 20 min.",
        website: null,
        country: "IN",
        metrics: brand
          ? metrics({ followers: 12400 })
          : metrics({
              followers: 46200,
              median_views: 18400,
              average_views: 22100,
              average_likes: 940,
              average_comments: 61,
              posts_last_30_days: 9,
              total_content: 214,
            }),
      };
    case Platform.Bluesky:
      return {
        display_name: nameFromHandle(handle.split(".")[0]),
        account_type: null,
        profile_url: `https://bsky.app/profile/${handle}`,
        bio: brand ? "Millet snacks from Mumbai." : "Food, mostly.",
        website: null,
        country: null,
        metrics: brand
          ? metrics({ followers: 940 })
          : metrics({
              followers: 3200,
              average_likes: 41,
              average_comments: 6,
              engagement_rate: 0.021,
              posts_last_30_days: 22,
              total_content: 640,
            }),
      };
    case Platform.FACEBOOK:
      return {
        display_name: name,
        account_type: "PAGE",
        profile_url: `https://facebook.com/${handle}`,
        bio: "",
        website: null,
        country: null,
        metrics: metrics({
          followers: 12400,
          average_likes: 180,
          average_comments: 12,
          engagement_rate: 0.016,
          posts_last_30_days: 10,
          total_content: 380,
        }),
      };
  }
}

/** The social_accounts row a finished connection becomes. */
export function accountFromConnection(
  connection: MockConnection,
  accountId: string,
  contentItemsCount: number,
): SocialAccount {
  const verified = connection.mode === ConnectionMode.OAuth;
  const brand = connection.profileKind === ProfileKind.Brand;
  const data = platformData(connection);
  const day = 24 * 60 * 60 * 1000;
  return {
    id: accountId,
    platform: connection.platform,
    handle: connection.handle,
    display_name: data.display_name,
    profile_url: data.profile_url,
    account_type: data.account_type,
    status: verified ? SocialAccountStatus.Verified : SocialAccountStatus.Public,
    verified_by_oauth: verified,
    data_provenance: verified ? DataProvenance.AuthorizedApi : DataProvenance.PublicObservable,
    permissions: verified
      ? [brand ? "read_profile_and_followers" : "read_posts_and_stats", "read_only"]
      : ["public_data"],
    token_expires_at: verified ? new Date(Date.now() + 60 * day).toISOString() : null,
    last_synced_at: now(),
    metrics: data.metrics,
    content_items_count: contentItemsCount,
  };
}
