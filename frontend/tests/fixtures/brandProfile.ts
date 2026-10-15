import {
  type BrandProfile,
  BrandProfileStatus,
  BrandSetupSection,
  BrandSetupStep,
  SectionStatus,
} from "@/services/Brands/types";

export function brandFixture(overrides: Partial<BrandProfile> = {}): BrandProfile {
  return {
    id: "brand-1",
    user_id: "1",
    status: BrandProfileStatus.Draft,
    setup_step: BrandSetupStep.Company,
    completed_steps: [BrandSetupStep.ConnectAccounts, BrandSetupStep.WhatWeFound],
    completeness: {
      score: 0.15,
      publish_threshold: 0.6,
      sections: [
        { section: BrandSetupSection.Connect, status: SectionStatus.Done, weight: 0.15 },
        { section: BrandSetupSection.Company, status: SectionStatus.NotStarted, weight: 0.5 },
        { section: BrandSetupSection.Products, status: SectionStatus.NotStarted, weight: 0.35 },
      ],
    },
    brand_name: "Aurum Foods",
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
    field_sources: { brand_name: "INSTAGRAM" as BrandProfile["field_sources"]["brand_name"] },
    social_accounts: [],
    products: [],
    documents: [],
    campaign_count: 0,
    is_discoverable: false,
    published_at: null,
    updated_at: "2026-10-12T09:00:00Z",
    ...overrides,
  };
}
