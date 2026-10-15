import {
  CollaborationType,
  ContentAnalysisStatus,
  type CreatorProfile,
  CreatorProfileStatus,
  CreatorSetupStep,
  TravelScope,
} from "@/services/Creators/types";
import {
  DataProvenance,
  Platform,
  type SocialAccount,
  SocialAccountStatus,
} from "@/services/Social/types";

export function profileFixture(overrides: Partial<CreatorProfile> = {}): CreatorProfile {
  return {
    id: "c1",
    user_id: "1",
    status: CreatorProfileStatus.Draft,
    setup_step: CreatorSetupStep.Basics,
    completed_steps: [CreatorSetupStep.ConnectAccounts],
    completeness: { score: 0.2, publish_threshold: 0.6, sections: [] },
    display_name: "Priya Nair",
    headline: null,
    bio: null,
    profile_image_url: null,
    country_code: "IN",
    city: null,
    travel_scope: TravelScope.None,
    languages: ["en"],
    field_sources: {},
    categories: [],
    content_topics: [],
    content_formats: [],
    custom_formats: [],
    content_analysis: {
      status: ContentAnalysisStatus.NotAvailable,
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
    },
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
    updated_at: "2026-10-10T09:00:00Z",
    ...overrides,
  };
}

/** A connected account: the rest of setup only opens once a profile has one. */
export function accountFixture(platform: Platform = Platform.Instagram): SocialAccount {
  return {
    id: platform,
    platform,
    handle: "priya",
    display_name: null,
    profile_url: null,
    account_type: null,
    status: SocialAccountStatus.Verified,
    verified_by_oauth: true,
    data_provenance: DataProvenance.AuthorizedApi,
    permissions: [],
    token_expires_at: null,
    last_synced_at: null,
    metrics: null,
    content_items_count: 30,
  };
}
