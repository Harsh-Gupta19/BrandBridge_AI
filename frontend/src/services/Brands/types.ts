// Brand profile API contract (D01–D06), from the V6 data map (migration 0010_brand_presence).
// The backend mirror will live in backend/app/schemas/brand.py; keep both in step.
//
//   GET    /brands/me                                -> BrandProfile (404 until a profile exists)
//   POST   /brands                                   -> BrandProfile (first save; creates it)
//   PUT    /brands/{brandId}                         -> BrandProfile (every later "Save and continue")
//   GET    /brands/me/setup/found                    -> BrandFound (D02 "What we found")
//   POST   /brands/{brandId}/social-accounts         -> BrandProfile (add by handle, no sign-in)
//   POST   /brands/{brandId}/documents               -> BrandDocument (creator guidelines PDF)
//   GET    /brands/me/documents                      -> BrandDocument[] (with ingest status)
//   GET    /brands/me/documents/{documentId}         -> BrandDocument (poll while reading)
//   GET    /brands/me/dashboard                      -> BrandDashboard (D05)
//
// Social accounts are the shared social_accounts rows with profile_kind = BRAND; connecting goes
// through /integrations exactly like creators (see services/Integrations).

import type { Platform, SocialAccount } from "@/services/Creators/types";

export enum BrandProfileStatus {
  NotStarted = "NOT_STARTED",
  Draft = "DRAFT",
  Published = "PUBLISHED",
}

/**
 * Every screen of brand setup, in order: D01 → D02 → D03 → D04 → "Profile complete".
 * Campaigns (D07–D09) are not part of setup: they open once the profile is complete.
 */
export enum BrandSetupStep {
  ConnectAccounts = "CONNECT_ACCOUNTS",
  WhatWeFound = "WHAT_WE_FOUND",
  Company = "COMPANY",
  Products = "PRODUCTS",
  Complete = "COMPLETE",
}

/** The three sections of the brand stepper and completeness meter (15 / 50 / 35 %). */
export enum BrandSetupSection {
  Connect = "CONNECT",
  Company = "COMPANY",
  Products = "PRODUCTS",
}

export enum SectionStatus {
  NotStarted = "NOT_STARTED",
  InProgress = "IN_PROGRESS",
  Done = "DONE",
}

export interface BrandSectionCompleteness {
  section: BrandSetupSection;
  status: SectionStatus;
  weight: number;
}

export interface BrandCompleteness {
  /** 0–1, brand_profiles.completeness_score. Computed by the server. */
  score: number;
  publish_threshold: number;
  sections: BrandSectionCompleteness[];
}

/** brand_profiles fields a connected account can fill in (D02). */
export type BrandPrefillField =
  | "brand_name"
  | "logo_uri"
  | "description"
  | "website_url"
  | "country_code";

/** Who wrote a field last: the platform that pre-filled it, or the brand ("BRAND"). */
export type BrandFieldSource = Platform | "BRAND";

export enum BrandProductStatus {
  Active = "ACTIVE",
  Retired = "RETIRED",
}

/** brand_products. */
export interface BrandProduct {
  id: string;
  name: string;
  category: string | null;
  description: string | null;
  price_inr: number | null;
  status: BrandProductStatus;
  retired_at: string | null;
}

export enum DocumentIngestStatus {
  Pending = "PENDING",
  Processing = "PROCESSING",
  Ready = "READY",
  Failed = "FAILED",
}

/** documents with owner_type = BRAND; `sections` counts its document_chunks. */
export interface BrandDocument {
  id: string;
  filename: string;
  document_type: string;
  page_count: number | null;
  ingest_status: DocumentIngestStatus;
  sections: number | null;
  error: string | null;
  created_at: string;
}

export interface BrandProfile {
  id: string;
  user_id: string;
  status: BrandProfileStatus;
  setup_step: BrandSetupStep;
  completed_steps: BrandSetupStep[];
  completeness: BrandCompleteness;

  brand_name: string;
  industry: string | null;
  /** Market vertical: a taxonomy category id (older rows may hold a word like "beauty"). */
  vertical?: string | null;
  website_url: string | null;
  description: string | null;
  logo_uri: string | null;
  city: string | null;
  country_code: string;
  contact_name: string | null;
  contact_email: string | null;
  gstin: string | null;
  default_payment_terms_days: number;
  website_verified_at: string | null;
  field_sources: Partial<Record<BrandPrefillField, BrandFieldSource>>;

  social_accounts: SocialAccount[];
  products: BrandProduct[];
  documents: BrandDocument[];
  /** Campaigns the brand has started. Not part of profile completeness. */
  campaign_count: number;

  is_discoverable: boolean;
  published_at: string | null;
  updated_at: string;
}

// ---- D02 "What we found" ----------------------------------------------------------

export interface FoundField {
  field: BrandPrefillField;
  value: string | null;
  /** The account the value came from, `null` when nothing could be read. */
  source: Platform | null;
  /** The brand had already typed this field, so the account didn't overwrite it. */
  kept_yours: boolean;
}

export interface BrandFound {
  fields: FoundField[];
  /** What the accounts can't tell us, still to add on D03/D04. */
  remaining: ("industry" | "city" | "contact" | "billing" | "products" | "guidelines")[];
}

// ---- Writes -----------------------------------------------------------------------

/** brand_profiles columns a client may send. completeness_score etc. are server-computed. */
export interface BrandProfileFields {
  brand_name?: string;
  industry?: string | null;
  vertical?: string | null;
  website_url?: string | null;
  description?: string | null;
  logo_uri?: string | null;
  city?: string | null;
  country_code?: string;
  contact_name?: string | null;
  contact_email?: string | null;
  gstin?: string | null;
  default_payment_terms_days?: number;
}

/** A product row on D04. New rows have no id; a retired one sends status RETIRED. */
export interface BrandProductWrite {
  id?: string;
  name: string;
  category: string | null;
  /** Left out: the stored description is kept. Empty clears it. */
  description?: string | null;
  price_inr: number | null;
  status: BrandProductStatus;
}

/**
 * Body of POST /brands and PUT /brands/{brandId}. Each step sends only its own sections; the
 * server writes brand_profiles, brand_products and social_accounts, moves setup_step on and
 * recomputes completeness.
 */
export interface BrandProfileWrite {
  setup_step: BrandSetupStep;
  /**
   * Autosave and "Save draft": write the fields but don't mark the step done or move setup on.
   * "Save and continue" leaves it out.
   */
  draft?: boolean;
  profile?: BrandProfileFields;
  /** Finished connections (see Integrations); the server saves the account it read itself. */
  social_accounts?: { connection_id: string }[];
  /** The full product list: rows left out are untouched, RETIRED rows get retired_at. */
  products?: BrandProductWrite[];
  /** POST /brands/{id}/publish in the data map; allowed at completeness ≥ 0.60. */
  publish?: boolean;
}

export interface AddByHandleRequest {
  platform: Platform;
  handle: string;
}

// ---- D05 Brand home ------------------------------------------------------------

export interface PendingDecision {
  id: string;
  kind: "APPLICATION" | "DRAFT" | "CAPTION" | "BRIEF";
  title: string;
  detail: string;
  campaign_id: string;
  /** The creator it is about (applications, drafts, captions). */
  creator_name: string | null;
  /** Match score 0–1, when there is a creator. */
  match: number | null;
}

/** "This quarter" on D05. Every value null until there is data behind it. */
export interface BrandQuarter {
  /** Share of the biggest live campaign's budget committed so far, and its title. */
  spent_share: number | null;
  spent_campaign: string | null;
  /** Median cost per 1,000 views across delivered collaborations. */
  median_cpm_inr: number | null;
  completed_collaborations: number;
  /** Share of invitations creators accepted. */
  invitations_accepted: number | null;
  /** The best-performing post so far. */
  best_views: number | null;
  best_views_label: string | null;
}

export interface BrandDashboard {
  pending: PendingDecision[];
  live_campaigns: number;
  committed_spend_inr: number;
  budget_inr: number;
  creators_signed: number;
  /** Signed collaborations not yet finished, and how they split across campaigns. */
  active_collaborations: number;
  active_collaborations_detail: string | null;
  quarter: BrandQuarter;
  /** Median cost per 1,000 views this quarter; null until a collaboration delivered. */
  median_cpm_inr: number | null;
}
