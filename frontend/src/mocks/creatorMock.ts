import { nextStep, SETUP_STEPS } from "@/features/creators/setup/setupFlow";
import {
  type AvailabilityRange,
  type Completeness,
  ContentAnalysisStatus,
  ContentFormat,
  type ContentItem,
  type ContentItemPage,
  type ContentItemQuery,
  ContentType,
  type CreatorProfile,
  CreatorProfileStatus,
  type CreatorProfileWrite,
  CreatorSetupSection,
  CreatorSetupStep,
  type ProfileField,
  SectionStatus,
  TravelScope,
} from "@/services/Creators/types";
import { Platform } from "@/services/Social/types";

import {
  accountFromConnection,
  finishedConnection,
  type MockConnection,
  nameFromHandle,
  newId as id,
  now,
  platformData,
  POSTS_PER_CONNECTION,
} from "./connectionMock";

export { cancelConnection, getConnection, MockConflict, startConnection } from "./connectionMock";

// An in-browser stand-in for the creator API, used by MSW when VITE_API_MOCKS=true and by tests.
// It mirrors the backend: saving the profile with a finished connection id stores the account,
// its numbers and posts, and completeness is recomputed on every write.

const STORAGE_KEY = "brandbridge.mock.creatorProfiles";
const POSTS_READ_MS = 300;

type StoredProfile = CreatorProfile & {
  analysis_started_at: number | null;
  content_items: ContentItem[];
};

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

function tokenPayload(authorization: string | null): { sub?: string; email?: string } {
  const token = authorization?.replace(/^Bearer\s+/i, "");
  try {
    return JSON.parse(atob(token?.split(".")[1] ?? "")) as { sub?: string; email?: string };
  } catch {
    return {};
  }
}

/** The JWT `sub`, so each signed-in user gets their own mock profile. */
export function userKey(authorization: string | null) {
  return tokenPayload(authorization).sub ?? "anonymous";
}

/** The signed-in email (the access token carries it); recognises seeded test accounts. */
export function userEmail(authorization: string | null) {
  return tokenPayload(authorization).email?.toLowerCase() ?? null;
}

const SAMPLE_CAPTIONS = [
  "Ragi dosa with 22 g protein, ready in 15 minutes",
  "Meal prep Sunday: 5 lunches under ₹600",
  "Jowar upma that keeps you full till lunch",
  "What I eat in a training day",
  "High-protein millet khichdi",
];

/** What saving a finished connection writes: the account and its posts. */
function connectionAccount(connection: MockConnection, accountId: string) {
  const data = platformData(connection);
  const day = 24 * 60 * 60 * 1000;
  const account = accountFromConnection(connection, accountId, POSTS_PER_CONNECTION);
  const mediaTypes = {
    [Platform.Instagram]: [ContentType.Reel, ContentType.Story, ContentType.Carousel, ContentType.Post],
    [Platform.YouTube]: [ContentType.Video, ContentType.Short],
    [Platform.Bluesky]: [ContentType.Post],
    [Platform.FACEBOOK]: [ContentType.Post, ContentType.Video],
  }[connection.platform];
  const items: ContentItem[] = Array.from({ length: POSTS_PER_CONNECTION }, (_, index) => ({
    id: id(),
    platform: connection.platform,
    external_content_id: `${connection.platform}-${connection.handle}-${index}`,
    media_type: mediaTypes[index % mediaTypes.length],
    caption: SAMPLE_CAPTIONS[index % SAMPLE_CAPTIONS.length],
    published_at: new Date(Date.now() - index * 2 * day).toISOString(),
    url: data.profile_url,
    view_count: connection.platform === Platform.Bluesky ? null : 12000 + ((index * 7919) % 30000),
    like_count: 600 + index * 13,
    comment_count: 40 + (index % 7),
    share_count: connection.platform === Platform.YouTube ? null : 12 + (index % 5),
    organic_or_sponsored: "UNKNOWN",
    data_provenance: account.data_provenance,
  }));
  const prefill = {
    display_name: nameFromHandle(connection.handle),
    bio: "Nutritionist turned recipe creator. High-protein Indian food, mostly under 20 minutes. I test everything in my own kitchen before it goes up.",
    profile_image_url: null,
    country_code: "IN",
    languages: ["en"],
  };
  return { account, items, prefill };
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


/** POST /creators: creates the profile, or updates it when it already exists. */
export function createProfile(
  user: string,
  body: CreatorProfileWrite,
): { profile: CreatorProfile; created: boolean } {
  const profiles = loadAll();
  const existing = profiles[user];
  if (existing) {
    applyWrite(existing, body);
    recompute(existing);
    saveAll(profiles);
    return { profile: present(existing), created: false };
  }

  const profile: StoredProfile = {
    id: id(),
    user_id: user,
    status: CreatorProfileStatus.Draft,
    setup_step: CreatorSetupStep.ConnectAccounts,
    completed_steps: [],
    completeness: { score: 0, publish_threshold: 0.6, sections: [] },
    display_name: body.profile?.display_name ?? "",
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
      collaboration_types: [],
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
    content_items: [],
  };

  applyWrite(profile, body);
  recompute(profile);
  profiles[user] = profile;
  saveAll(profiles);
  return { profile: present(profile), created: true };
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

export function listContent(
  user: string,
  creatorId: string,
  query: ContentItemQuery,
): ContentItemPage | null {
  const profile = loadAll()[user];
  if (!profile || profile.id !== creatorId) return null;
  const limit = query.limit ?? 20;
  const offset = query.offset ?? 0;
  const items = (profile.content_items ?? [])
    .filter((item) => !query.platform || item.platform === query.platform)
    .sort((a, b) => (b.published_at ?? "").localeCompare(a.published_at ?? ""));
  return { items: items.slice(offset, offset + limit), total: items.length, limit, offset };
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
  const { analysis_started_at: _started, content_items: _items, ...rest } = profile;
  void _started;
  void _items;
  return structuredClone(rest);
}

function applyWrite(profile: StoredProfile, body: CreatorProfileWrite) {
  if (body.social_accounts?.length) {
    for (const write of body.social_accounts) saveConnection(profile, write.connection_id);
    startAnalysis(profile);
  }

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

  if (body.preferences) profile.preferences = { ...profile.preferences, ...body.preferences };
  if (body.rate_card) {
    profile.rate_card = body.rate_card.items.filter(
      (item) => item.offered && item.rate_amount != null,
    );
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

/** What the server's adapters do: store the account and posts, pre-fill empty fields. */
function saveConnection(profile: StoredProfile, connectionId: string) {
  const connection = finishedConnection(connectionId);
  const accountId =
    profile.social_accounts.find((entry) => entry.platform === connection.platform)?.id ?? id();
  const { account, items, prefill } = connectionAccount(connection, accountId);
  profile.social_accounts = [
    ...profile.social_accounts.filter((entry) => entry.platform !== connection.platform),
    account,
  ];
  profile.content_items = [
    ...(profile.content_items ?? []).filter((item) => item.platform !== connection.platform),
    ...items,
  ];
  for (const [field, value] of Object.entries(prefill)) {
    const key = field as keyof typeof prefill;
    const current = profile[key];
    if (value == null || (Array.isArray(current) ? current.length : current)) continue;
    Object.assign(profile, { [key]: value });
    if (field === "display_name" || field === "bio") {
      profile.field_sources[field] = connection.platform;
    }
  }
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
