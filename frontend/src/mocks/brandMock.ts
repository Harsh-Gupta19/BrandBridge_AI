import {
  BRAND_SECTIONS,
  BRAND_STEPS,
  COMPANY_REQUIRED_FIELDS,
  nextBrandStep,
} from "@/features/brands/setup/brandSetupFlow";
import {
  type AddByHandleRequest,
  type BrandDocument,
  type BrandFound,
  type BrandPrefillField,
  type BrandProduct,
  BrandProductStatus,
  type BrandProfile,
  BrandProfileStatus,
  type BrandProfileWrite,
  BrandSetupSection,
  BrandSetupStep,
  DocumentIngestStatus,
  SectionStatus,
} from "@/services/Brands/types";
import {
  ConnectionMode,
  ConnectionStage,
  type SocialConnection,
} from "@/services/Integrations/types";
import {
  DataProvenance,
  Platform,
  ProfileKind,
  SocialAccountStatus,
} from "@/services/Social/types";

import {
  accountFromConnection,
  externalConnection,
  finishedConnection,
  MockConflict,
  nameFromHandle,
  newId,
  now,
  platformData,
} from "./connectionMock";

// An in-browser stand-in for the brand API (D01–D05), used by MSW when VITE_API_MOCKS=true and
// by tests. It mirrors the planned backend: a finished connection is saved as a social_accounts
// row with profile_kind = BRAND, the first read fills only empty brand fields (Instagram, then
// YouTube, then Bluesky), brand accounts never get posts, and completeness is recomputed on
// every write.

const STORAGE_KEY = "brandbridge.mock.brandProfiles";
const INGEST_MS = 4000;

type StoredDocument = BrandDocument & { started_at: number };
type StoredProfile = Omit<BrandProfile, "documents" | "campaign_count"> & {
  documents: StoredDocument[];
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

/** How many campaigns a brand has, and whether one was confirmed (the "First campaign" step). */
export interface CampaignCounter {
  count: (brandId: string) => number;
  confirmed: (brandId: string) => boolean;
}

let campaigns: CampaignCounter = { count: () => 0, confirmed: () => false };

/** campaignMock registers itself, so completeness can see the first campaign. */
export function registerCampaigns(counter: CampaignCounter) {
  campaigns = counter;
}

const PREFILL_ORDER = [Platform.Instagram, Platform.YouTube, Platform.Bluesky];

// ---- Reads ------------------------------------------------------------------------

export function getProfile(user: string): BrandProfile | null {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile) return null;
  advanceDocuments(profile);
  recompute(profile);
  saveAll(profiles);
  return present(profile);
}

export function getFound(user: string): BrandFound | null {
  const profile = loadAll()[user];
  if (!profile) return null;
  const fields: BrandPrefillField[] = [
    "brand_name",
    "logo_uri",
    "description",
    "website_url",
    "country_code",
  ];
  const remaining: BrandFound["remaining"] = [];
  if (!profile.industry) remaining.push("industry");
  if (!profile.city) remaining.push("city");
  if (!profile.contact_email) remaining.push("contact");
  if (!profile.gstin) remaining.push("billing");
  if (!profile.products.some((product) => product.status === BrandProductStatus.Active))
    remaining.push("products");
  if (!profile.documents.length) remaining.push("guidelines");
  return {
    fields: fields.map((field) => {
      const source = profile.field_sources[field];
      const value = field === "country_code" && !source ? null : profile[field] || null;
      return {
        field,
        value: value as string | null,
        source: source && source !== "BRAND" ? source : null,
        kept_yours: source === "BRAND" && Boolean(value),
      };
    }),
    remaining,
  };
}

export function profileIdFor(user: string): string | null {
  return loadAll()[user]?.id ?? null;
}

// ---- Writes -----------------------------------------------------------------------

/** POST /brands: creates the profile, or updates it when it already exists. */
export function createProfile(
  user: string,
  body: BrandProfileWrite,
): { profile: BrandProfile; created: boolean } {
  const profiles = loadAll();
  const existing = profiles[user];
  if (existing) {
    applyWrite(existing, body);
    saveAll(profiles);
    return { profile: present(existing), created: false };
  }
  const profile: StoredProfile = {
    id: newId(),
    user_id: user,
    status: BrandProfileStatus.Draft,
    setup_step: BrandSetupStep.ConnectAccounts,
    completed_steps: [],
    completeness: { score: 0, publish_threshold: 0.6, sections: [] },
    brand_name: "",
    industry: null,
    website_url: null,
    description: null,
    logo_uri: null,
    city: null,
    country_code: "IN",
    contact_name: null,
    contact_email: null,
    gstin: null,
    default_payment_terms_days: 14,
    website_verified_at: null,
    field_sources: {},
    social_accounts: [],
    products: [],
    documents: [],
    is_discoverable: false,
    published_at: null,
    updated_at: now(),
  };
  applyWrite(profile, body);
  profiles[user] = profile;
  saveAll(profiles);
  return { profile: present(profile), created: true };
}

export function updateProfile(
  user: string,
  brandId: string,
  body: BrandProfileWrite,
): BrandProfile | null {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile || profile.id !== brandId) return null;
  applyWrite(profile, body);
  saveAll(profiles);
  return present(profile);
}

export function addByHandle(
  user: string,
  brandId: string,
  body: AddByHandleRequest,
): BrandProfile | null {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile || profile.id !== brandId) return null;
  const handle = body.handle.trim().replace(/^@/, "");
  // YouTube and Bluesky are looked up publicly; Instagram is saved by handle only, no tick.
  const lookedUp = body.platform !== Platform.Instagram;
  const connection = {
    id: newId(),
    platform: body.platform,
    mode: ConnectionMode.PublicLookup,
    profileKind: ProfileKind.Brand,
    handle,
    startedAt: 0,
    cancelled: false,
  };
  const existingId = profile.social_accounts.find((entry) => entry.platform === body.platform)?.id;
  const account = accountFromConnection(connection, existingId ?? newId(), 0);
  profile.social_accounts = [
    ...profile.social_accounts.filter((entry) => entry.platform !== body.platform),
    lookedUp
      ? account
      : {
          ...account,
          display_name: null,
          status: SocialAccountStatus.HandleOnly,
          data_provenance: DataProvenance.CreatorProvided,
          permissions: [],
          metrics: null,
          last_synced_at: null,
        },
  ];
  if (lookedUp) prefill(profile, connection.platform, platformData(connection));
  recompute(profile);
  profile.updated_at = now();
  saveAll(profiles);
  return present(profile);
}

export function disconnectAccount(user: string, accountId: string) {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile) return false;
  const before = profile.social_accounts.length;
  profile.social_accounts = profile.social_accounts.filter((entry) => entry.id !== accountId);
  if (profile.social_accounts.length === before) return false;
  recompute(profile);
  saveAll(profiles);
  return true;
}

export function addDocument(
  user: string,
  brandId: string,
  file: { name: string; size: number },
): BrandDocument | null {
  const profiles = loadAll();
  const profile = profiles[user];
  if (!profile || profile.id !== brandId) return null;
  const duplicate = profile.documents.find(
    (entry) => entry.filename === file.name && entry.ingest_status !== DocumentIngestStatus.Failed,
  );
  if (duplicate) throw new MockConflict("This file is already uploaded — we skipped the copy.");
  const document: StoredDocument = {
    id: newId(),
    filename: file.name,
    document_type: "BRAND_GUIDELINES",
    page_count: null,
    ingest_status: DocumentIngestStatus.Processing,
    sections: null,
    error: null,
    created_at: now(),
    started_at: Date.now(),
  };
  profile.documents.push(document);
  recompute(profile);
  saveAll(profiles);
  return stripDocument(document);
}

function applyWrite(profile: StoredProfile, body: BrandProfileWrite) {
  for (const { connection_id } of body.social_accounts ?? []) {
    const real = externalConnection(connection_id);
    if (real) {
      saveRealConnection(profile, real);
      continue;
    }
    const connection = finishedConnection(connection_id);
    if (connection.profileKind !== ProfileKind.Brand) {
      throw new MockConflict("That connection was started for a creator profile.");
    }
    const accountId =
      profile.social_accounts.find((entry) => entry.platform === connection.platform)?.id ??
      newId();
    profile.social_accounts = [
      ...profile.social_accounts.filter((entry) => entry.platform !== connection.platform),
      accountFromConnection(connection, accountId, 0),
    ];
    prefill(profile, connection.platform, platformData(connection));
  }

  if (body.profile?.brand_name) {
    const taken = Object.values(loadAll()).some(
      (other) =>
        other.id !== profile.id &&
        other.brand_name.trim().toLowerCase() === body.profile!.brand_name!.trim().toLowerCase(),
    );
    // uq_brand_name_ci: one brand per name, ignoring case.
    if (taken) {
      throw new MockConflict(
        "Another brand on BrandBridge already uses this name. If it's yours, contact support to claim it.",
      );
    }
  }

  if (body.profile) {
    const prefillable = new Set<string>([
      "brand_name",
      "logo_uri",
      "description",
      "website_url",
      "country_code",
    ]);
    for (const [field, value] of Object.entries(body.profile)) {
      if (value === undefined) continue;
      const key = field as keyof typeof body.profile;
      if (prefillable.has(field) && profile[key] !== value) {
        profile.field_sources[field as BrandPrefillField] = "BRAND";
      }
      Object.assign(profile, { [key]: value });
    }
  }

  if (body.products) {
    for (const write of body.products) {
      const existing = write.id ? profile.products.find((entry) => entry.id === write.id) : null;
      const retiring = write.status === BrandProductStatus.Retired;
      const product: BrandProduct = {
        id: existing?.id ?? newId(),
        name: write.name.trim(),
        category: write.category,
        description: existing?.description ?? null,
        price_inr: write.price_inr,
        status: write.status,
        retired_at: retiring ? (existing?.retired_at ?? now()) : null,
      };
      profile.products = existing
        ? profile.products.map((entry) => (entry.id === existing.id ? product : entry))
        : [...profile.products, product];
    }
  }

  if (!body.draft) {
    if (!profile.completed_steps.includes(body.setup_step)) {
      profile.completed_steps.push(body.setup_step);
    }
    const order = (step: BrandSetupStep) => BRAND_STEPS.findIndex((config) => config.step === step);
    const following = nextBrandStep(body.setup_step, presentForFlow(profile)) ?? body.setup_step;
    if (order(following) > order(profile.setup_step)) profile.setup_step = following;
  }

  recompute(profile);
  if (body.publish) {
    if (profile.completeness.score < profile.completeness.publish_threshold) {
      throw new MockConflict("Your brand profile needs to be at least 60% complete to publish.");
    }
    profile.status = BrandProfileStatus.Published;
    profile.is_discoverable = true;
    profile.published_at = profile.published_at ?? now();
  }
  profile.updated_at = now();
}

/** A connection the real backend read (signed in for real): save it from its preview. */
function saveRealConnection(profile: StoredProfile, connection: SocialConnection) {
  if (connection.stage !== ConnectionStage.Done) {
    throw new MockConflict(
      "This account hasn't finished connecting yet. Wait for it, or connect again.",
    );
  }
  const preview = connection.preview ?? {};
  const verified = connection.mode === ConnectionMode.OAuth;
  const handle = (preview.handle ?? "").replace(/^@/, "");
  const profileUrl = {
    [Platform.Instagram]: `https://instagram.com/${handle}`,
    [Platform.YouTube]: `https://youtube.com/@${handle}`,
    [Platform.Bluesky]: `https://bsky.app/profile/${handle}`,
    [Platform.FACEBOOK]: `https://facebook.com/${handle}`,
  }[connection.platform];
  const accountId =
    profile.social_accounts.find((entry) => entry.platform === connection.platform)?.id ?? newId();
  profile.social_accounts = [
    ...profile.social_accounts.filter((entry) => entry.platform !== connection.platform),
    {
      id: accountId,
      platform: connection.platform,
      handle,
      display_name: preview.display_name ?? null,
      profile_url: profileUrl,
      account_type: null,
      status: verified ? SocialAccountStatus.Verified : SocialAccountStatus.Public,
      verified_by_oauth: verified,
      data_provenance: verified ? DataProvenance.AuthorizedApi : DataProvenance.PublicObservable,
      permissions: verified ? ["read_profile_and_followers", "read_only"] : ["public_data"],
      token_expires_at: null,
      last_synced_at: now(),
      metrics: {
        followers: preview.followers ?? null,
        median_views: null,
        average_views: null,
        average_likes: null,
        average_comments: null,
        engagement_rate: null,
        posts_last_30_days: null,
        sample_size: null,
        total_content: null,
        captured_at: now(),
      },
      content_items_count: 0,
    },
  ];
  const values: Partial<Record<BrandPrefillField, string | null>> = {
    brand_name: preview.display_name ?? null,
    logo_uri: preview.profile_image_url ?? null,
  };
  for (const [field, value] of Object.entries(values) as [BrandPrefillField, string | null][]) {
    const source = profile.field_sources[field];
    if (!value || source === "BRAND") continue;
    const outranked =
      source &&
      PREFILL_ORDER.indexOf(source as Platform) > PREFILL_ORDER.indexOf(connection.platform);
    if (!profile[field] || outranked) {
      Object.assign(profile, { [field]: value });
      profile.field_sources[field] = connection.platform;
    }
  }
}

/** What the adapters do for a brand: fill only empty fields, Instagram first. */
function prefill(
  profile: StoredProfile,
  platform: Platform,
  data: ReturnType<typeof platformData>,
) {
  const rank = (source: string | undefined) =>
    source && source !== "BRAND" ? PREFILL_ORDER.indexOf(source as Platform) : -1;
  const values: Partial<Record<BrandPrefillField, string | null>> = {
    brand_name: data.display_name || nameFromHandle(data.profile_url.split("/").pop() ?? ""),
    description: data.bio ? data.bio.slice(0, 280) : null,
    logo_uri: null,
    website_url: data.website,
    country_code: data.country,
  };
  for (const [field, value] of Object.entries(values) as [BrandPrefillField, string | null][]) {
    if (!value) continue;
    const source = profile.field_sources[field];
    if (source === "BRAND") continue;
    const empty = field === "country_code" ? !source : !profile[field];
    // A later account only fills a field an earlier-ranked account left empty.
    const outranks = source && rank(source) > PREFILL_ORDER.indexOf(platform);
    if (empty || outranks) {
      Object.assign(profile, { [field]: value });
      profile.field_sources[field] = platform;
    }
  }
}

// ---- Documents --------------------------------------------------------------------

function advanceDocuments(profile: StoredProfile) {
  for (const document of profile.documents) {
    if (document.ingest_status !== DocumentIngestStatus.Processing) continue;
    if (Date.now() - document.started_at < INGEST_MS) continue;
    const scanned = /scan/i.test(document.filename);
    document.ingest_status = scanned ? DocumentIngestStatus.Failed : DocumentIngestStatus.Ready;
    document.error = scanned ? "This PDF is a scan with no text we can read." : null;
    document.page_count = 12;
    document.sections = scanned ? 0 : 38;
  }
}

function stripDocument({ started_at: _started, ...document }: StoredDocument): BrandDocument {
  void _started;
  return document;
}

// ---- Completeness -----------------------------------------------------------------

function status(done: boolean, started: boolean) {
  if (done) return SectionStatus.Done;
  return started ? SectionStatus.InProgress : SectionStatus.NotStarted;
}

function recompute(profile: StoredProfile) {
  const done = (step: BrandSetupStep) => profile.completed_steps.includes(step);
  const companyFields = COMPANY_REQUIRED_FIELDS.map((field) => profile[field]);
  const activeProducts = profile.products.filter((p) => p.status === BrandProductStatus.Active);

  const statuses: Record<BrandSetupSection, SectionStatus> = {
    [BrandSetupSection.Connect]: status(profile.social_accounts.length > 0, false),
    [BrandSetupSection.Company]: status(
      companyFields.every(Boolean) && done(BrandSetupStep.Company),
      companyFields.some(Boolean),
    ),
    [BrandSetupSection.Products]: status(
      activeProducts.length > 0 && done(BrandSetupStep.Products),
      activeProducts.length > 0 || profile.documents.length > 0,
    ),
  };
  const sections = BRAND_SECTIONS.map(({ section, weight }) => ({
    section,
    status: statuses[section],
    weight,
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
  profile.completeness = {
    score: Math.round(score * 1000) / 1000,
    publish_threshold: 0.6,
    sections,
  };
}

function presentForFlow(profile: StoredProfile): BrandProfile {
  return { ...profile, documents: [], campaign_count: 0 };
}

function present(profile: StoredProfile): BrandProfile {
  recompute(profile);
  return structuredClone({
    ...profile,
    documents: profile.documents.map(stripDocument),
    campaign_count: campaigns.count(profile.id),
  });
}
