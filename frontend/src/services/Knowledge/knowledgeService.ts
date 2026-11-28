import { api } from "@/services/apiClient";

import type { KnowledgeAnswer, KnowledgeAskBody } from "./types";

// The active role decides the scope: a brand asks its own documents, a creator the products
// of campaigns they're linked to. The server builds the scope; the body never carries it.
// The role goes out as X-Active-Role on every request (the apiClient interceptor).
export const knowledgeService = {
  ask: (signal: AbortSignal, body: KnowledgeAskBody) =>
    api.post<KnowledgeAnswer>("/knowledge/ask", body, { signal }),
};
