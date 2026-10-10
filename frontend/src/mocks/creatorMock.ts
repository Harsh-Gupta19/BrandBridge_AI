import { nextStep, SETUP_STEPS } from "@/features/creators/setup/setupFlow";
import {
  type AvailabilityRange,
  CollaborationType,
  type Completeness,
  ContentAnalysisStatus,
  ContentFormat,
  ContentType,
  type CreatorProfile,
  CreatorProfileStatus,
  type CreatorProfileWrite,
  CreatorSetupSection,
  CreatorSetupStep,
  DataProvenance,
  type ProfileField,
  Platform,
  SectionStatus,
  type SocialAccount,
  SocialAccountStatus,
  type SocialAccountWrite,
  TravelScope,
} from "@/services/Creators/types";
import {
  ConnectionMode,
  ConnectionStage,
  type SocialConnection,
  type SocialConnectionResult,
  type StartConnectionRequest,
} from "@/services/Integrations/types";

// An in-browser stand-in for the creator and integration APIs, used by MSW in development.
// It mirrors what the backend will do: build the profile from the first connected account,
// read posts in the background, and compute completeness on every write.

const STORAGE_KEY = "brandbridge.mock.creatorProfiles";
const POSTS_READ_MS = 300;

type StoredProfile = CreatorProfile & { analysis_started_at: number | null };

function loadAll(): Record<string, StoredProfile> {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}") as Record<string, StoredProfile>;
  } catch {
    return {};
  }
}

function saveAll(profiles: Record<string, StoredProfile>) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(profiles));
  } catch {
    // Storage full or blocked: the mock just forgets on reload.
  }
}

/** The JWT `sub`, so each signed-in user gets their own mock profile. */
export function userKey(authorization: string | null) {
  const token = authorization?.replace(/^Bearer\s+/i, "");
  try {
    const payload = JSON.parse(atob(token?.split(".")[1] ?? "")) as { sub?: string };
    return payload.sub ?? "anonymous";
  } catch {
    return "anonymous";
  }
}

const now = () => new Date().toISOString();
const id = () => crypto.randomUUID();

function nameFromHandle(handle: string) {
  return handle
    .replace(/^@/, "")
    .split(/[._-]+/)
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(" ");
}

// ---- Connections ------------------------------------------------------------

interface MockConnection {
  id: string;
  platform: Platform;
  mode: ConnectionMode;
  handle: string;
  startedAt: number;
}

const connections = new Map<string, MockConnection>();

const STAGE_TIMES = { authorize: 1500, profile: 1200, posts: 4500 };
const POSTS_PER_CONNECTION = 30;

export function startConnection(
  platform: Platform,
  body: StartConnectionRequest,
): SocialConnection {
  const connection: MockConnection = {
    id: id(),
    platform,
    mode: body.mode,
    handle: body.handle.replace(/^@/, "") || "priya.nair",
    startedAt: Date.now(),
  };
  connections.set(connection.id, connection);
  return describeConnection(connection);
}

export function getConnection(connectionId: string): SocialConnection | null {
  const connection = connections.get(connectionId);
  return connection ? describeConnection(connection) : null;
}

function describeConnection(connection: MockConnection): SocialConnection {
  const authorize = connection.mode === ConnectionMode.OAuth ? STAGE_TIMES.authorize : 0;
  const elapsed = Date.now() - connection.startedAt;
  const postsStart = authorize + STAGE_TIMES.profile;
  const doneAt = postsStart + STAGE_TIMES.posts;

  const stage =
    elapsed < authorize
      ? ConnectionStage.Authorizing
      : elapsed < postsStart
        ? ConnectionStage.ReadingProfile
        : elapsed < doneAt
          ? ConnectionStage.ReadingPosts
          : ConnectionStage.Done;

  const postsRead =
    stage === ConnectionStage.Done
      ? POSTS_PER_CONNECTION
      : stage === ConnectionStage.ReadingPosts
        ? Math.floor(((elapsed - postsStart) / STAGE_TIMES.posts) * POSTS_PER_CONNECTION)
        : 0;

  return {
    id: connection.id,
    platform: connection.platform,
    mode: connection.mode,
    stage,
    // A real OAuth start returns the provider URL; the mock approves on its own.
    authorization_url: null,
    posts_read: postsRead,
    posts_total: POSTS_PER_CONNECTION,
    error: null,
    result: stage === ConnectionStage.Done ? connectionResult(connection) : null,
  };
}

const SAMPLE_CAPTIONS = [
  "Ragi dosa with 22 g protein, ready in 15 minutes",
  "Meal prep Sunday: 5 lunches under ₹600",
  "Jowar upma that keeps you full till lunch",
  "What I eat in a training day",
  "High-protein millet khichdi",
];

function connectionResult(connection: MockConnection): SocialConnectionResult {
  const verified = connection.mode === ConnectionMode.OAuth;
  const capturedAt = now();
  const handle = connection.handle;
  const platformData = {
    [Platform.Instagram]: {
      display_name: nameFromHandle(handle),
      account_type: "Business",
      profile_url: `https://instagram.com/${handle}`,
      metrics: {
        followers: 84200,
        median_views: 28400,
        average_views: 41830,
        engagement_rate: 0.047,
        posts_last_30_days: 14,
        sample_size: 30,
        total_content: 412,
        captured_at: capturedAt,
      },
      mediaTypes: [ContentType.Reel, ContentType.Story, ContentType.Carousel, ContentType.Post],
    },
    [Platform.YouTube]: {
      display_name: `${nameFromHandle(handle)} Kitchen`,
      account_type: "Channel",
      profile_url: `https://youtube.com/@${handle}`,
      metrics: {
        followers: 46200,
        median_views: 18400,
        average_views: 22100,
        engagement_rate: null,
        posts_last_30_days: 9,
        sample_size: 30,
        total_content: 214,
        captured_at: capturedAt,
      },
      mediaTypes: [ContentType.Video, ContentType.Short],
    },
    [Platform.Bluesky]: {
      display_name: nameFromHandle(handle.split(".")[0]),
      account_type: "Personal",
      profile_url: `https://bsky.app/profile/${handle}`,
      metrics: {
        followers: 3200,
        median_views: null,
        average_views: null,
        engagement_rate: 0.021,
        posts_last_30_days: 22,
        sample_size: 30,
        total_content: 640,
        captured_at: capturedAt,
      },
      mediaTypes: [ContentType.Post],
    },
  }[connection.platform];

  const day = 24 * 60 * 60 * 1000;
  return {
    account: {
      platform: connection.platform,
      external_account_id: `${connection.platform.toLowerCase()}-${handle}`,
      handle,
      display_name: platformData.display_name,
      profile_url: platformData.profile_url,
      account_type: platformData.account_type,
      verified_by_oauth: verified,
      data_provenance: verified ? DataProvenance.AuthorizedApi : DataProvenance.PublicObservable,
      permissions: verified ? ["read_posts_and_stats", "read_only"] : ["public_data"],
      token_expires_at: verified ? new Date(Date.now() + 60 * day).toISOString() : null,
      metrics: platformData.metrics,
      content_items: Array.from({ length: POSTS_PER_CONNECTION }, (_, index) => ({
        external_content_id: `${connection.platform}-${handle}-${index}`,
        media_type: platformData.mediaTypes[index % platformData.mediaTypes.length],
        caption: SAMPLE_CAPTIONS[index % SAMPLE_CAPTIONS.length],
        published_at: new Date(Date.now() - index * 2 * day).toISOString(),
        metrics: { views: 12000 + ((index * 7919) % 30000), likes: 600 + index * 13, comments: 40 },
      })),
    },
    profile_prefill: {
      display_name: nameFromHandle(handle),
      headline: "Clean-eating recipes for people who lift",
      bio: "Nutritionist turned recipe creator. High-protein Indian food, mostly under 20 minutes. I test everything in my own kitchen before it goes up.",
      profile_image_url: null,
      country_code: "IN",
      city: "Mumbai, Maharashtra",
      languages: ["en"],
    },
  };
}

// ---- Profiles ---------------------------------------------------------------

export function getProfile(user: string): CreatorProfile | null {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile) return null;
  advanceAnalysis(profile);
  saveAll(profiles);
  return present(profile);
}

export function createProfile(user: string, body: CreatorProfileWrite): CreatorProfile | "exists" {
  const profiles = loadAll();
  if (profiles[user]) return "exists";

  const source = body.social_accounts?.[0]?.platform;
  const prefill = body.profile ?? {};
  const profile: StoredProfile = {
    id: id(),
    user_id: user,
    status: CreatorProfileStatus.Draft,
    setup_step: CreatorSetupStep.ConnectAccounts,
    completed_steps: [],
    completeness: { score: 0, publish_threshold: 0.6, sections: [] },
    display_name: prefill.display_name ?? "",
    headline: null,
    bio: null,
    profile_image_url: null,
    country_code: null,
    city: null,
    travel_scope: TravelScope.None,
    languages: [],
    field_sources: {},
    categories: [],
    content_topics: [],
    content_formats: [],
    custom_formats: [],
    content_analysis: emptyAnalysis(ContentAnalysisStatus.NotAvailable),
    preferences: {
      min_rate_inr: null,
      max_campaigns_month: null,
      responds_within_hours: null,
      collaboration_types: [CollaborationType.Paid],
      excluded_categories: [],
      values_statement: null,
      is_paused: false,
    },
    rate_card: [],
    bundles: [],
    availability: [],
    social_accounts: [],
    is_discoverable: false,
    published_at: null,
    updated_at: now(),
    analysis_started_at: null,
  };

  applyWrite(profile, { ...body, profile: undefined });
  Object.assign(profile, stripUndefined(prefill));
  if (source) {
    for (const field of ["display_name", "headline", "bio", "profile_image_url", "city"] as const) {
      if (prefill[field]) profile.field_sources[field] = source;
    }
  }
  recompute(profile);

  profiles[user] = profile;
  saveAll(profiles);
  return present(profile);
}

export function updateProfile(
  user: string,
  creatorId: string,
  body: CreatorProfileWrite,
): CreatorProfile | null {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile || profile.id !== creatorId) return null;
  advanceAnalysis(profile);
  applyWrite(profile, body);
  recompute(profile);
  saveAll(profiles);
  return present(profile);
}

export function syncAccount(user: string, accountId: string): SocialAccount | null {
  const profiles = loadAll();
  const account = profiles[user]?.social_accounts.find((entry) => entry.id === accountId);
  if (!account) return null;
  account.last_synced_at = now();
  if (account.metrics) account.metrics.captured_at = account.last_synced_at;
  saveAll(profiles);
  return account;
}

export function disconnectAccount(user: string, accountId: string) {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile) return false;
  const before = profile.social_accounts.length;
  profile.social_accounts = profile.social_accounts.filter((entry) => entry.id !== accountId);
  recompute(profile);
  saveAll(profiles);
  return profile.social_accounts.length < before;
}

function stripUndefined<T extends object>(value: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(value).filter(([, entry]) => entry !== undefined),
  ) as Partial<T>;
}

function present(profile: StoredProfile): CreatorProfile {
  const { analysis_started_at: _ignored, ...rest } = profile;
  void _ignored;
  return structuredClone(rest);
}

function applyWrite(profile: StoredProfile, body: CreatorProfileWrite) {
  if (body.profile) {
    const { suggestion_decision, ...fields } = body.profile;
    for (const [field, value] of Object.entries(stripUndefined(fields))) {
      const key = field as keyof typeof fields;
      if (
        JSON.stringify(profile[key]) !== JSON.stringify(value) &&
        field in profile.field_sources
      ) {
        profile.field_sources[field as ProfileField] = "CREATOR";
      }
    }
    Object.assign(profile, stripUndefined(fields));
    if (suggestion_decision !== undefined) profile.content_analysis.decision = suggestion_decision;
  }

  if (body.social_accounts?.length) {
    for (const write of body.social_accounts) upsertAccount(profile, write);
    startAnalysis(profile);
  }

  if (body.preferences) profile.preferences = { ...profile.preferences, ...body.preferences };
  if (body.rate_card) {
    profile.rate_card = body.rate_card.items;
    profile.bundles = body.rate_card.bundles;
  }
  if (body.availability) profile.availability = body.availability as AvailabilityRange[];

  if (!profile.completed_steps.includes(body.setup_step))
    profile.completed_steps.push(body.setup_step);
  const order = (step: CreatorSetupStep) => SETUP_STEPS.findIndex((config) => config.step === step);
  const following = nextStep(body.setup_step, profile) ?? CreatorSetupStep.Review;
  if (order(following) > order(profile.setup_step)) profile.setup_step = following;

  if (body.publish) {
    recompute(profile);
    if (profile.completeness.score >= profile.completeness.publish_threshold) {
      profile.status = CreatorProfileStatus.Published;
      profile.published_at = now();
      profile.is_discoverable = body.profile?.is_discoverable ?? true;
    }
  }
  profile.updated_at = now();
}

function upsertAccount(profile: StoredProfile, write: SocialAccountWrite) {
  const account: SocialAccount = {
    id: profile.social_accounts.find((entry) => entry.platform === write.platform)?.id ?? id(),
    platform: write.platform,
    handle: write.handle,
    display_name: write.display_name,
    profile_url: write.profile_url,
    account_type: write.account_type,
    status: write.verified_by_oauth ? SocialAccountStatus.Verified : SocialAccountStatus.Public,
    verified_by_oauth: write.verified_by_oauth,
    data_provenance: write.data_provenance,
    permissions: write.permissions,
    token_expires_at: write.token_expires_at,
    last_synced_at: now(),
    metrics: write.metrics,
    content_items_count: write.content_items.length,
  };
  profile.social_accounts = [
    ...profile.social_accounts.filter((entry) => entry.platform !== write.platform),
    account,
  ];
}

// ---- Content analysis -------------------------------------------------------

function emptyAnalysis(status: ContentAnalysisStatus): CreatorProfile["content_analysis"] {
  return {
    status,
    posts_read: 0,
    posts_total: 0,
    analysed_at: null,
    topics: [],
    languages: [],
    detected_formats: [],
    suggested_categories: [],
    suggested_topics: [],
    low_content_categories: [],
    decision: null,
  };
}

function startAnalysis(profile: StoredProfile) {
  const total = profile.social_accounts.reduce(
    (sum, account) => sum + account.content_items_count,
    0,
  );
  profile.content_analysis = {
    ...emptyAnalysis(ContentAnalysisStatus.Running),
    posts_total: total,
  };
  profile.analysis_started_at = Date.now();
}

function advanceAnalysis(profile: StoredProfile) {
  const analysis = profile.content_analysis;
  if (analysis.status !== ContentAnalysisStatus.Running || profile.analysis_started_at == null)
    return;

  const read = Math.floor((Date.now() - profile.analysis_started_at) / POSTS_READ_MS);
  analysis.posts_read = Math.min(read, analysis.posts_total);
  if (read < analysis.posts_total) return;

  const platforms = new Set(profile.social_accounts.map((account) => account.platform));
  const detected = [
    { format: ContentFormat.InstagramReel, seen: 18, platform: Platform.Instagram },
    { format: ContentFormat.InstagramStory, seen: 9, platform: Platform.Instagram },
    { format: ContentFormat.InstagramCarousel, seen: 8, platform: Platform.Instagram },
    { format: ContentFormat.InstagramStaticPost, seen: 4, platform: Platform.Instagram },
    { format: ContentFormat.YouTubeLongForm, seen: 12, platform: Platform.YouTube },
    { format: ContentFormat.YouTubeShorts, seen: 18, platform: Platform.YouTube },
    { format: ContentFormat.BlueskyPost, seen: 30, platform: Platform.Bluesky },
  ];

  profile.content_analysis = {
    ...analysis,
    status: ContentAnalysisStatus.Ready,
    posts_read: analysis.posts_total,
    analysed_at: now(),
    topics: [
      { label: "Millet & grains", share: 0.41 },
      { label: "High-protein meal prep", share: 0.36 },
      { label: "Gym vlogs", share: 0.23 },
    ],
    languages: [
      { code: "en", share: 0.7 },
      { code: "hi", share: 0.22 },
      { code: "mr", share: 0.08 },
    ],
    detected_formats: detected
      .filter((entry) => platforms.has(entry.platform))
      .map(({ format, seen }) => ({ format, seen })),
    suggested_categories: ["food", "fitness", "health"],
    suggested_topics: ["millet & grains", "high-protein meal prep", "gym vlogs"],
    low_content_categories: [
      { category: "beauty", share: 0 },
      { category: "travel", share: 0.02 },
      { category: "tech", share: 0 },
      { category: "finance", share: 0 },
    ],
  };
  profile.analysis_started_at = null;
}

// ---- Completeness -----------------------------------------------------------

const WEIGHTS: Record<CreatorSetupSection, number> = {
  [CreatorSetupSection.Connect]: 0.2,
  [CreatorSetupSection.Profile]: 0.3,
  [CreatorSetupSection.Rates]: 0.3,
  [CreatorSetupSection.Values]: 0.2,
};

function status(done: boolean, started: boolean) {
  if (done) return SectionStatus.Done;
  return started ? SectionStatus.InProgress : SectionStatus.NotStarted;
}

function recompute(profile: StoredProfile) {
  const done = (step: CreatorSetupStep) => profile.completed_steps.includes(step);
  const prefs = profile.preferences;

  const basics = Boolean(
    profile.display_name && profile.headline && profile.city && profile.languages.length,
  );
  const content = Boolean(
    profile.categories.length && profile.content_formats.length + profile.custom_formats.length,
  );
  const priced = profile.rate_card.some((item) => item.offered && (item.rate_amount ?? 0) > 0);
  const limits =
    prefs.min_rate_inr != null &&
    prefs.max_campaigns_month != null &&
    prefs.responds_within_hours != null &&
    prefs.collaboration_types.length > 0;

  const statuses: Record<CreatorSetupSection, SectionStatus> = {
    [CreatorSetupSection.Connect]: status(
      profile.social_accounts.length > 0 || done(CreatorSetupStep.ConnectAccounts),
      false,
    ),
    [CreatorSetupSection.Profile]: status(basics && content, basics || content),
    [CreatorSetupSection.Rates]: status(priced && limits, priced || limits),
    [CreatorSetupSection.Values]: status(
      done(CreatorSetupStep.Values),
      prefs.excluded_categories.length > 0 || Boolean(prefs.values_statement),
    ),
  };

  const sections = Object.values(CreatorSetupSection).map((section) => ({
    section,
    status: statuses[section],
    weight: WEIGHTS[section],
  }));
  const score = sections.reduce(
    (sum, entry) =>
      sum +
      entry.weight *
        (entry.status === SectionStatus.Done
          ? 1
          : entry.status === SectionStatus.InProgress
            ? 0.5
            : 0),
    0,
  );
  const completeness: Completeness = {
    score: Math.round(score * 1000) / 1000,
    publish_threshold: 0.6,
    sections,
  };
  profile.completeness = completeness;
}
