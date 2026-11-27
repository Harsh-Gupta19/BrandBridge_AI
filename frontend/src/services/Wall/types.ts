// Mirrors backend/app/schemas/wall.py (the Wall: posts, threads, follows).

export type PostKind = "IDEA" | "OPEN_CALL" | "RESULT" | "QUESTION" | "TIP";

/** DRAFT: only its author reads it. CLOSED: an open call its author closed. */
export type PostStatus = "DRAFT" | "PUBLISHED" | "CLOSED" | "REMOVED";

export interface WallAuthor {
  profile_id: string;
  role: "BRAND" | "CREATOR";
  name: string;
}

export type Audience = "EVERYONE" | "FOLLOWERS";

/** The campaign an open call links to, with the terms the card shows. */
export interface LinkedCampaign {
  id: string;
  title: string;
  status: string;
  brand_name: string;
  starts_on: string | null;
  ends_on: string | null;
  max_rate_inr: number | null;
  content_types: string[];
  constraints: string[];
  geographies: string[];
  languages: string[];
  exclusivity_days: number | null;
  exclusivity_scope: string | null;
}

export interface WallPost {
  id: string;
  author: WallAuthor;
  kind: PostKind;
  body: string;
  topics: string[];
  linked_campaign: LinkedCampaign | null;
  status: PostStatus;
  reply_count: number;
  reaction_count: number;
  reacted_by_me: boolean;
  following_author: boolean;
  is_mine: boolean;
  audience: Audience;
  created_at: string | null;
  edited_at: string | null;
  /** My own proposal on the linked campaign (creator viewers). */
  my_proposal_id?: string | null;
  /** The first comment of an open call, shown under the card in the feed. */
  top_comment?: WallComment | null;
}

export interface WallComment {
  id: string;
  author: WallAuthor;
  body: string;
  created_at: string | null;
  /** A creator with a proposal on the post's linked campaign. */
  applied: boolean;
}

/** The stored match for (linked campaign, me). The Wall never computes or changes it. */
export interface PairMatch {
  campaign_id: string;
  /** The viewer's creator profile, for the link to B12. */
  creator_id: string | null;
  reciprocal: number | null;
  brand_side: number | null;
  creator_side: number | null;
}

export interface AuthorAbout {
  profile_id: string;
  role: "BRAND" | "CREATOR";
  name: string;
  subtitle: string | null;
  city: string | null;
  website: string | null;
  description: string | null;
  followers: number;
  posts: number;
  payment_terms_days: number | null;
}

export interface OpenCall {
  post_id: string;
  campaign: LinkedCampaign;
  my_match: number | null;
}

export interface WallThread {
  post: WallPost;
  comments: WallComment[];
  my_match: PairMatch | null;
  my_proposal_id: string | null;
  author_about: AuthorAbout | null;
  other_open_calls: OpenCall[];
}

export interface WallFeed {
  items: WallPost[];
  next_cursor: string | null;
  me: WallAuthor | null;
  /** Published posts per kind, for the filter tabs. */
  counts: Partial<Record<PostKind, number>>;
}

export interface PostCreate {
  kind: PostKind;
  body: string;
  topics: string[];
  linked_campaign_id?: string | null;
  audience?: Audience;
  /** Saved for me only until I publish it. */
  draft?: boolean;
}

/** Changes to my own post: edit or publish a draft, close or reopen an open call. */
export interface PostUpdate {
  kind?: PostKind;
  body?: string;
  topics?: string[];
  linked_campaign_id?: string | null;
  audience?: Audience;
  publish?: boolean;
  closed?: boolean;
}

export interface FollowOut {
  profile_id: string;
  kind: string;
  following: boolean;
}

export interface ProfileCard {
  profile_id: string;
  role: "BRAND" | "CREATOR";
  name: string;
  subtitle: string | null;
  following: boolean;
}

export interface WallSidebar {
  following: ProfileCard[];
  trending: { topic: string; posts: number }[];
  suggestions: ProfileCard[];
}

export interface WallResponse {
  creator_id: string;
  name: string;
  city: string | null;
  languages: string[];
  applied: boolean;
  commented: boolean;
  match: number | null;
  latest_at: string | null;
  proposal_id: string | null;
  /** The brand user's own creator profile: no Invite. */
  is_me?: boolean;
}

/** F04: creators who applied via, or commented on, my open call. */
export interface WallResponses {
  post_id: string;
  campaign_id: string | null;
  applied: number;
  strong: number;
  commented_only: number;
  items: WallResponse[];
}

/** F05: my posts and comments, and how people responded. */
export interface WallActivity {
  posts_count: number;
  reactions: number;
  comments_received: number;
  followers: number;
  following: number;
  posts: WallPost[];
  comments: {
    id: string;
    body: string;
    created_at: string | null;
    post_id: string;
    post_excerpt: string;
  }[];
}
