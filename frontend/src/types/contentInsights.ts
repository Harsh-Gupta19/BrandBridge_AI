// B17 Content insights (backend/app/schemas/content_insights.py). Labels are taxonomy ids.
import type { ContentModel, StaleReason } from "./creatorAnalysis";

export type InsightsFilter = "all" | "cant_tell" | "paid" | "fixed";

export interface ContentAreaCard {
  category: string;
  share: number;
  posts: number;
  top_subcategories: string[];
  example_item_ids: string[];
}

// GET /creators/me/content-insights
export interface ContentInsights {
  creator_id: string;
  status: "pending" | "ready" | "stale";
  stale_reasons: StaleReason[];
  models: ContentModel[];
  usable_for_matching: boolean;
  posts_read: number;
  posts_total: number;
  posts_gated: number;
  areas_count: number;
  /** 0..1; null without the paid-post model. */
  paid_share: number | null;
  /** The paid share by intent: brand_sponsored, affiliate_marketplace, self_promotion. */
  paid_shares: Record<string, number>;
  fixes: number;
  areas: ContentAreaCard[];
}

export interface PostTopic {
  category: string | null;
  subcategory: string | null;
  score: number | null;
  /** MODEL: the topic model · CREATOR: your fix · GATED: too short to tell. */
  source: "MODEL" | "CREATOR" | "GATED";
}

export interface InsightPost {
  item_id: string;
  platform: string | null;
  caption_excerpt: string;
  published_at: string | null;
  url: string | null;
  topic: PostTopic;
  language: string | null;
  paid: { value: string | null; rule_decided: boolean };
  fixed: boolean;
  /** What the post is for (taxonomy intent id); null when the post was not read. */
  intent?: string | null;
  /** Editorial format ids (a post can have several). */
  formats?: string[];
}

// GET /creators/me/content-insights/posts
export interface InsightPostsPage {
  items: InsightPost[];
  total: number;
  counts: Record<InsightsFilter, number>;
  hidden_failed: number;
  hidden_pending: number;
}

// POST /creators/me/content-items/{item_id}/topic
export interface TopicFix {
  category: string;
  subcategory?: string | null;
}
