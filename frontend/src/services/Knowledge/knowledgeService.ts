import { useAuthStore } from "@/features/auth/authStore";
import { api } from "@/services/apiClient";

import type { KnowledgeAnswer, KnowledgeAskBody } from "./types";

// The active role decides the scope: a brand asks its own documents, a creator the products
// of campaigns they're linked to. The server builds the scope; the body never carries it.
function roleHeaders() {
  const { activeRole, user } = useAuthStore.getState();
  const role = activeRole ?? user?.roles[0];
  return role ? { "X-Active-Role": role } : undefined;
}

export const knowledgeService = {
  ask: (signal: AbortSignal, body: KnowledgeAskBody) =>
    api.post<KnowledgeAnswer>("/knowledge/ask", body, { signal, headers: roleHeaders() }),
};
