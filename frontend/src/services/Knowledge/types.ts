// Ask your documents (docs/rag/README.md §16).
//   POST /knowledge/ask -> KnowledgeAnswer   (X-Active-Role picks brand or creator scope)

export type KnowledgeStatus = "ANSWERED" | "NOT_COVERED" | "OUT_OF_SCOPE";
export type KnowledgeRoute = "SEARCH" | "OPPORTUNITIES";
export type KnowledgeFallback = "none" | "extractive" | "search_only";
export type KnowledgeLanguage = "en" | "hi" | "hinglish";

export interface KnowledgeAskBody {
  question: string;
  campaign_id?: string;
  product_id?: string;
  /** Continue a saved thread (VITE_RAG_CONVERSATIONS_ENABLED); omitted starts a new one. */
  conversation_id?: string;
}

/** A source of the answer; `snippet` is up to 200 characters of that excerpt. */
export interface KnowledgeCitation {
  document_id: string;
  title: string;
  section_title: string | null;
  page_from: number | null;
  page_to: number | null;
  snippet: string;
  /** AI_SAMPLE_GUIDELINE: a sample guideline written by BrandBridge AI, not issued by the brand. */
  source_kind?: "DOCUMENT" | "AI_SAMPLE_GUIDELINE";
}

export interface KnowledgeAnswer {
  status: KnowledgeStatus;
  answer: string;
  route: KnowledgeRoute | null;
  /** The page that can help instead, for marketplace questions. */
  target: "search" | "opportunities" | null;
  fallback: KnowledgeFallback;
  language: KnowledgeLanguage;
  citations: KnowledgeCitation[];
  /** Set only when a cited source is an AI sample guideline (the label to show). */
  disclaimer?: string | null;
  /** The saved thread this answer belongs to; null while conversations are off on the API. */
  conversation_id?: string | null;
  cache_hit: boolean;
  prompt_version: string;
  latency_ms: number;
}

// Saved Ask conversations (B4): GET/DELETE /knowledge/conversations[/{id}].

export interface KnowledgeConversation {
  conversation_id: string;
  /** The thread's first question. */
  title: string;
  /** The campaign it was started in; null when it isn't about one campaign. */
  campaign_id: string | null;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeConversationsPage {
  items: KnowledgeConversation[];
  total: number;
  limit: number;
  offset: number;
}

/** One saved question and its answer as it was shown (label and source_kind included). */
export interface KnowledgeConversationMessage {
  id: string;
  question: string;
  answer: string;
  status: KnowledgeStatus;
  campaign_id: string | null;
  product_id: string | null;
  citations: KnowledgeCitation[];
  disclaimer: string | null;
  created_at: string;
}

export interface KnowledgeConversationHistory {
  conversation_id: string;
  title: string;
  messages: KnowledgeConversationMessage[];
}
