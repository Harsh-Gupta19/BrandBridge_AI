import { api } from "@/services/apiClient";

import type {
  KnowledgeAnswer,
  KnowledgeAskBody,
  KnowledgeConversationHistory,
  KnowledgeConversationsPage,
} from "./types";

// The active role decides the scope: a brand asks its own documents, a creator the products
// of campaigns they're linked to. The server builds the scope; the body never carries it.
// The role goes out as X-Active-Role on every request (the apiClient interceptor).
export const knowledgeService = {
  ask: (signal: AbortSignal, body: KnowledgeAskBody) =>
    api.post<KnowledgeAnswer>("/knowledge/ask", body, { signal }),

  // Saved Ask threads (B4, only with VITE_RAG_CONVERSATIONS_ENABLED): your own, for the active role.
  conversations: {
    list: (signal: AbortSignal, limit = 50) =>
      api.get<KnowledgeConversationsPage>("/knowledge/conversations", { params: { limit }, signal }),
    history: (signal: AbortSignal, conversationId: string) =>
      api.get<KnowledgeConversationHistory>(`/knowledge/conversations/${conversationId}`, { signal }),
    remove: (signal: AbortSignal, conversationId: string) =>
      api.delete<void>(`/knowledge/conversations/${conversationId}`, { signal }),
  },
};
