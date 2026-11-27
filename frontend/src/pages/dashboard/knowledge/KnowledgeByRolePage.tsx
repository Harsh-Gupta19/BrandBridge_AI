import { useAuthStore } from "@/features/auth/authStore";

import { CreatorKnowledgeHomePage } from "./CreatorKnowledgeHomePage";
import { KnowledgePage } from "./KnowledgePage";

// /dashboard/knowledge: D10 (the brand's documents, unchanged) for the brand role, B15a (draft)
// for the creator role.
export function KnowledgeByRolePage() {
  const activeRole = useAuthStore((state) => state.activeRole);
  return activeRole === "CREATOR" ? <CreatorKnowledgeHomePage /> : <KnowledgePage />;
}

export { KnowledgeByRolePage as Component };
